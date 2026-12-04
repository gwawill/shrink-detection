"""The investigation team: six agents that split a case, argue once, then agree (Part C, T29).

    uv run python -m shrink.agent.team finding P-W3-small-losses

    coordinator --ask_specialists--> theft, writeoffs, transfers, receiving (the ones it picks)
                                     each investigates its own kind of loss -> submit_brief
                                     then the critic re-checks all briefs   -> submit_review
    coordinator --send_objection---> the specialist concerned replies once  -> submit_brief
    coordinator --submit_case------> the final case file

Every agent is the same loop from loop.py, with its own instructions, tools and limits. The trick
that keeps this small: the coordinator's tools *run the other agents*. Calling `ask_specialists`
runs the chosen specialists and then the critic, and hands their briefs and objections back as
the tool's result. Calling `send_objection` runs one specialist's short reply.

Every agent's steps go into one run (kind `team_investigation`), told apart by the `agent`
column, and every result in the whole team shares one [step n] numbering, so the coordinator can
cite evidence that a specialist found.

Rules (FR-20): the specialists are asked once; each objection can be sent back once; then the
coordinator must decide. A shared budget caps the whole team at 40 model calls and 10 minutes.
"""

import argparse
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import Any

from dotenv import load_dotenv
from sqlalchemy import Engine

from shrink.agent.client import ChatModel, DatabricksToolChat
from shrink.agent.investigate import PRODUCT_RULE, default_embedder, load_subject, task_text
from shrink.agent.loop import Limits, RunResult, Tool, ToolOutput, run_agent, to_json
from shrink.agent.store import RunStore
from shrink.agent.tools import CONFIDENCE, InvestigatorTools, check_choice, cited_steps
from shrink.brand import load_brand

# How the instructions name the business, from the brand file (T44).
COMPANY = load_brand().description

# ---- the roles ----------------------------------------------------------------------------

# name -> (the FR-8 pattern it owns, what that loss looks like, where to look first)
SPECIALISTS = {
    "theft": (
        "many_small_losses",
        "many products at one warehouse each come up a unit or two short with nothing "
        "recorded, far more than at the other warehouses (quiet insider theft); one product's "
        "loss is small, so the warehouse-level finding matters most",
        "list_findings with pattern many_small_losses for the warehouse (its evidence gives "
        "the product mix), then stock_gaps for the product",
    ),
    "writeoffs": (
        "employee_writeoffs",
        "one employee makes clearly more manual write-offs (adjusted events) than colleagues "
        "do for the same amount of work, often of small, easy-to-sell items",
        "list_findings with pattern employee_writeoffs and the warehouse only (the finding is "
        "about an employee, so it has no product), then event_breakdown with event_type "
        "adjusted, grouped by employee_id",
    ),
    "transfers": (
        "transfer_mismatch",
        "one warehouse sends transfers to another and they arrive short",
        "event_breakdown with event_type transferred_out and transferred_in, and list_findings "
        "with pattern transfer_mismatch",
    ),
    "receiving": (
        "one_dock",
        "deliveries at one dock are recorded as bigger than they were, so later counts come "
        "up short",
        "event_breakdown with event_type received grouped by dock_id, stock_gaps, and "
        "list_findings with pattern one_dock",
    ),
}
VERDICTS = ("fits", "does_not_fit", "unclear")

# specs/agent.md, section 1.4. The coordinator gets 6 rounds, 6 tool calls and 7 model calls
# (more than the spec's first guess): a real run used one round to ask, one per objection, and
# then needed a spare round to fix a refused case file.
SPECIALIST_LIMITS = Limits(rounds=6, tool_calls=8, model_calls=7, seconds=120)
REPLY_LIMITS = Limits(rounds=3, tool_calls=4, model_calls=4, seconds=90)
CRITIC_LIMITS = Limits(rounds=4, tool_calls=6, model_calls=5, seconds=120)
COORDINATOR_LIMITS = Limits(rounds=6, tool_calls=6, model_calls=7, seconds=600)
TEAM_MODEL_CALLS = 40
TEAM_SECONDS = 600

COMMON_RULES = f"""
Rules:
- Every result you get starts with a label like [step 7]. Each evidence claim must cite the
  steps it comes from. Steps are numbered across the whole team, so numbers may not start at 1.
- Use only numbers you were given. Never invent ids, numbers or events.
- An honest "unclear" or "low" is better than a confident wrong answer.
{PRODUCT_RULE}
  For a specialist, that means "does_not_fit" or "unclear", not "fits".
"""


def specialist_instructions(name: str) -> str:
    pattern, looks_like, where = SPECIALISTS[name]
    return f"""\
You are the {name} specialist in a loss-prevention team at {COMPANY}
with five warehouses (W1 to W5). Your only question: is this loss caused by your pattern,
{pattern}? It looks like this: {looks_like}.

Start with {where}. Use at most 5 tool calls, then call submit_brief with your verdict:
"fits", "does_not_fit" or "unclear". Do not judge the other patterns; other specialists do that.
{COMMON_RULES}"""


CRITIC_INSTRUCTIONS = f"""\
You are the critic in a loss-prevention team. Specialists have each written a brief about one
kind of loss. Your job is to find claims that are weaker than they look: a "fits" resting on
tiny numbers, a share that is barely above normal (with 3 shifts, a third of events on one
shift is normal), a dock or employee that does not match the evidence, or evidence that was
never checked. Every "fits" brief has already passed an automatic check that it cites this
product's own data (T73), so do not object that it lacks product data; look for other
weaknesses. Do not object that the product's own link is small (one or two write-offs, one
short count) or older than 30 days: the rules above say a small or old link still counts (T74).

You may re-check claims with stock_gaps, event_breakdown or run_sql (at most 4 tool calls).
Then call submit_review with your objections, each aimed at one specialist. Only object when it
matters; an empty list is fine when the briefs hold up.
{COMMON_RULES}"""

COORDINATOR_INSTRUCTIONS = f"""\
You lead a loss-prevention team at {COMPANY}. You have no data tools:
your specialists investigate, a critic checks their work, and you decide.

1. Read the subject, then call ask_specialists with the specialists worth asking (1 to 4):
   theft (many small losses at one warehouse), writeoffs (one employee's write-offs),
   transfers (transfers arriving short), receiving (deliveries at one dock).
   You get their briefs and the critic's numbered objections back.
2. For each objection that could change the answer, call send_objection with its number. Each
   objection can be sent once; the specialist replies with an updated brief.
3. Call submit_case. Weigh the briefs, objections and replies. The pattern is the one whose
   specialist's verdict survived the critic; if none clearly did, use "unknown" or confidence
   "low". In objections_answered, say how each objection was settled.
{COMMON_RULES}"""


# ---- the shared budget --------------------------------------------------------------------


class Budget:
    """The whole team's model calls and time. Each agent gets the smaller of its own limits and
    what is left, always keeping enough for the coordinator to finish."""

    def __init__(self, model_calls=TEAM_MODEL_CALLS, seconds=TEAM_SECONDS, clock=time.monotonic):
        self.total = model_calls
        self.used = 0
        self.coordinator_used = 0
        self.clock = clock
        self.deadline = clock() + seconds

    def chat(self, chat: ChatModel, coordinator: bool = False) -> ChatModel:
        """Wrap the model so every call is counted against the budget."""

        def counted(messages, tools, tool_choice="auto"):
            self.used += 1
            if coordinator:
                self.coordinator_used += 1
            return chat(messages, tools, tool_choice)

        return counted

    def limits_for(self, base: Limits) -> Limits | None:
        """Limits for the next helper agent, or None if there is not enough budget left."""
        coordinator_reserve = COORDINATOR_LIMITS.model_calls - self.coordinator_used
        calls = min(base.model_calls, self.total - self.used - coordinator_reserve)
        seconds = min(base.seconds, self.deadline - self.clock())
        if calls < 2 or seconds < 10:
            return None
        return replace(base, model_calls=calls, seconds=seconds)


# ---- the team -----------------------------------------------------------------------------


@dataclass
class Brief:
    specialist: str
    verdict: str | None = None
    claim: str | None = None
    evidence: list[str] = field(default_factory=list)
    confidence: str | None = None
    note: str | None = None  # why there is no verdict, e.g. "did not finish: round limit (6)"

    def text(self) -> str:
        if self.verdict is None:
            return f"{self.specialist}: no brief ({self.note})"
        lines = [f"{self.specialist}: {self.verdict}, {self.confidence} confidence. {self.claim}"]
        lines += [f"  - {claim}" for claim in self.evidence]
        return "\n".join(lines)


class Team:
    """One team investigation. Holds the state the coordinator's tools share."""

    def __init__(
        self,
        chat: ChatModel,
        tools: InvestigatorTools,
        subject_text: str,
        budget: Budget,
        on_step: Callable | None = None,
        sql_runner: Any | None = None,
        search: bool = True,
    ):
        self.chat = budget.chat(chat)
        self.coordinator_chat = budget.chat(chat, coordinator=True)
        self.tools = tools
        self.subject_text = subject_text
        self.budget = budget
        self.on_step = on_step
        self.sql_runner = sql_runner
        self.search = search
        self.briefs: dict[str, Brief] = {}
        self.objections: list[tuple[str, str]] = []  # (specialist, objection)
        self.answered: set[int] = set()
        self.helper_tool_calls = 0

    # -- tools that agents share --

    def data_tools(self, names: tuple[str, ...] | None = None) -> list[Tool]:
        tools = [t for t in self.tools.tools(search=self.search) if not t.finishing]
        if self.sql_runner is not None:
            sql_tools = self.sql_runner.tools()
            for tool in sql_tools:
                tool.run = self.tools.numbered(tool.run)
            tools += sql_tools
        return [t for t in tools if names is None or t.name in names]

    def _check_evidence(self, evidence: Any) -> list[str]:
        if not isinstance(evidence, list) or not evidence:
            raise ValueError("evidence must be a list of claims, each citing [step n]")
        self.tools.check_case(
            likely_cause="-",
            pattern="unknown",
            confidence="low",
            confidence_reason="-",
            evidence=evidence,
            next_action="-",
        )
        return [str(claim) for claim in evidence]

    def _helper(self, agent: str, instructions: str, task: str, tools: list[Tool], base: Limits):
        limits = self.budget.limits_for(base)
        if limits is None:
            return None
        result = run_agent(
            self.chat, instructions, task, tools, limits, agent=agent, on_step=self.on_step
        )
        self.helper_tool_calls += result.tool_calls
        return result

    # -- specialists --

    def _brief_tool(self, name: str, keep_fits: bool = False) -> Tool:
        """The specialist's finishing tool. With `keep_fits` (a reply to an objection against a
        "fits" that passed the product check), the verdict must stay "fits" (T74)."""

        def check(verdict, claim, evidence, confidence):
            verdict = check_choice("verdict", verdict, VERDICTS)
            check_choice("confidence", confidence, CONFIDENCE)
            if not str(claim).strip():
                raise ValueError("claim is empty")
            if keep_fits and verdict != "fits":
                raise ValueError(
                    'your "fits" passed the check on this product\'s own data, and that data has '
                    'not changed. Keep "fits" and cite those steps again; if the objection is '
                    'right, lower your confidence (to "low" if need be) and say why in the claim'
                )
            self._check_evidence(evidence)
            if verdict == "fits":  # T73: "fits" needs the product's own data, as a case does
                self.tools.check_product_link(SPECIALISTS[name][0], evidence)

        return Tool(
            "submit_brief",
            "Finish with your brief about your own pattern.",
            {
                "verdict": {"type": "string", "enum": list(VERDICTS)},
                "claim": {"type": "string", "description": "One or two plain sentences."},
                "evidence": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Claims, each citing steps like [step 7].",
                },
                "confidence": {"type": "string", "enum": list(CONFIDENCE)},
            },
            required=["verdict", "claim", "evidence", "confidence"],
            run=check,
            finishing=True,
        )

    def _to_brief(self, name: str, result: RunResult | None) -> Brief:
        if result is None:
            return Brief(name, note="skipped: the team's budget ran out")
        if not result.result:
            return Brief(name, note=f"did not finish: {result.stop_reason}")
        values = result.result
        return Brief(
            name,
            str(values["verdict"]).lower(),
            values["claim"],
            [str(c) for c in values["evidence"]],
            str(values["confidence"]).lower(),
        )

    def run_specialist(self, name: str) -> Brief:
        result = self._helper(
            name,
            specialist_instructions(name),
            f"{self.subject_text}\n\nIs this {SPECIALISTS[name][0]}?",
            [*self.data_tools(), self._brief_tool(name)],
            SPECIALIST_LIMITS,
        )
        return self._to_brief(name, result)

    def linked_steps(self, brief: Brief) -> list[int]:
        """The steps a brief cites that read the product's own data (T74)."""
        cited = {n for claim in brief.evidence for n in cited_steps(claim)}
        return sorted(n for n in cited if n in self.tools.product_steps)

    def check_checked_fits(self, pattern: Any) -> None:
        """T75: while a "fits" brief that passed the product check stands, the case must name
        one of those patterns. Confidence may still be low. In run 176 the coordinator answered
        "unknown" although the write-offs specialist's checked "fits" survived its reply."""
        checked = {
            SPECIALISTS[name][0]: self.linked_steps(brief)
            for name, brief in self.briefs.items()
            if brief.verdict == "fits" and self.linked_steps(brief)
        }
        if not checked or str(pattern).strip().lower() in checked:
            return
        options = "; ".join(
            f"{p} ({', '.join(f'[step {n}]' for n in steps)})" for p, steps in checked.items()
        )
        raise ValueError(
            "a specialist's \"fits\" passed the check on this product's own data and still "
            f"stands, so the pattern must be one of: {options}. Cite those steps. If the "
            'objections weaken it, use confidence "low" and say why'
        )

    def run_reply(self, name: str, objection: str) -> Brief:
        brief = self.briefs[name]
        task = (
            f"{self.subject_text}\n\nYour brief was:\n{brief.text()}\n\n"
            f"The critic objects: {objection}\n\nCheck again if you need to (at most 2 tool "
            "calls), then call submit_brief with your updated brief. Change your verdict or "
            "confidence if the objection is right; keep them if your evidence holds."
        )
        steps = self.linked_steps(brief)
        keep_fits = brief.verdict == "fits" and bool(steps)
        if keep_fits:
            # T74: in real runs the reply dropped a correct link because the critic called it
            # small or old. The link is a fact in the product's data, so a reply may lower the
            # confidence but not drop the verdict. Quiet products never get this far: their
            # "fits" is refused by the check in the first place.
            cite = ", ".join(f"[step {n}]" for n in steps)
            task += (
                f'\n\nYour "fits" passed the automatic check that it cites this product\'s own '
                f'data: {cite}. That link stays: keep "fits" and cite those steps again. A link '
                "that is small (one or two events) or older than 30 days still counts. If the "
                "objection is right, lower your confidence and say why in the claim."
            )
        result = self._helper(
            name,
            specialist_instructions(name),
            task,
            [*self.data_tools(), self._brief_tool(name, keep_fits=keep_fits)],
            REPLY_LIMITS,
        )
        reply = self._to_brief(name, result)
        if keep_fits and reply.verdict is None:  # the reply did not finish: keep the link
            return replace(brief, confidence="low", note=f"reply {reply.note}")
        return reply

    # -- critic --

    def run_critic(self) -> list[tuple[str, str]]:
        asked = list(self.briefs)

        def check(objections):
            if not isinstance(objections, list):
                raise ValueError("objections must be a list (it may be empty)")
            for item in objections:
                if not isinstance(item, dict) or not str(item.get("objection", "")).strip():
                    raise ValueError("each objection needs a specialist and an objection text")
                check_choice("specialist", item.get("specialist"), tuple(asked))

        review = Tool(
            "submit_review",
            "Finish with your objections. An empty list means the briefs hold up.",
            {
                "objections": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "specialist": {"type": "string", "enum": asked},
                            "objection": {"type": "string"},
                        },
                        "required": ["specialist", "objection"],
                    },
                }
            },
            required=["objections"],
            run=check,
            finishing=True,
        )
        briefs = "\n\n".join(brief.text() for brief in self.briefs.values())
        result = self._helper(
            "critic",
            CRITIC_INSTRUCTIONS,
            f"{self.subject_text}\n\nThe briefs:\n{briefs}",
            [*self.data_tools(("stock_gaps", "event_breakdown", "run_sql")), review],
            CRITIC_LIMITS,
        )
        if result is None or not result.result:
            return []
        return [
            (str(item["specialist"]).lower(), str(item["objection"]))
            for item in result.result["objections"]
        ]

    # -- the coordinator's tools --

    def ask_specialists(self, specialists) -> ToolOutput:
        if self.briefs:
            raise ValueError("you already asked the specialists; send objections or submit")
        if not isinstance(specialists, list):
            raise ValueError('specialists must be a list, like ["theft", "receiving"]')
        names = [str(name).strip().lower() for name in specialists]
        if not names or len(set(names)) != len(names):
            raise ValueError("name 1 to 4 different specialists")
        for name in names:
            check_choice("specialist", name, tuple(SPECIALISTS))
        for name in names:
            self.briefs[name] = self.run_specialist(name)
        self.objections = self.run_critic()
        text = "Briefs:\n" + "\n\n".join(b.text() for b in self.briefs.values())
        if self.objections:
            text += "\n\nThe critic's objections:\n" + "\n".join(
                f"{n}. ({who}) {what}" for n, (who, what) in enumerate(self.objections, start=1)
            )
        else:
            text += "\n\nThe critic raised no objections. Go straight to submit_case."
        summary = f"{len(self.briefs)} brief(s), {len(self.objections)} objection(s)"
        return ToolOutput(text, len(self.briefs), summary)

    def send_objection(self, number) -> ToolOutput:
        if not self.briefs:
            raise ValueError("ask the specialists first")
        try:
            number = int(number)
        except (TypeError, ValueError):
            raise ValueError("number must be an objection number") from None
        if not 1 <= number <= len(self.objections):
            raise ValueError(f"there are {len(self.objections)} objection(s); pick one of them")
        if number in self.answered:
            raise ValueError(f"objection {number} was already sent back; it gets one reply only")
        self.answered.add(number)
        name, objection = self.objections[number - 1]
        self.briefs[name] = self.run_reply(name, objection)
        reply = self.briefs[name].text()
        return ToolOutput(f"Reply to objection {number}:\n{reply}", 1, f"{name} replied")

    def coordinator_tools(self) -> list[Tool]:
        investigator_case = next(t for t in self.tools.tools(search=False) if t.finishing)

        def check_case(objections_answered=None, **case):
            self.check_checked_fits(case.get("pattern"))
            self.tools.check_case(**case)
            if self.objections and not str(objections_answered or "").strip():
                raise ValueError("say in objections_answered how each objection was settled")

        submit_case = Tool(
            "submit_case",
            investigator_case.description,
            {
                **investigator_case.parameters,
                "objections_answered": {
                    "type": "string",
                    "description": "How each objection was settled (or 'none raised').",
                },
            },
            required=investigator_case.required,
            run=check_case,
            finishing=True,
        )
        return [
            Tool(
                "ask_specialists",
                "Ask specialists to investigate; the critic then reviews their briefs. Once only.",
                {
                    "specialists": {
                        "type": "array",
                        "items": {"type": "string", "enum": list(SPECIALISTS)},
                    }
                },
                required=["specialists"],
                run=self.ask_specialists,
            ),
            Tool(
                "send_objection",
                "Send one of the critic's objections back to its specialist for one reply.",
                {"number": {"type": "integer", "description": "The objection's number."}},
                required=["number"],
                run=self.send_objection,
            ),
            submit_case,
        ]


def investigate_team(
    engine: Engine,
    subject_type: str,
    subject_id: str,
    chat: ChatModel,
    trigger: str = "manual",
    embedder_factory: Callable[[], Any] | None = None,
    sql_runner: Any | None = None,
    on_step: Callable | None = None,
    budget: Budget | None = None,
    run_id: int | None = None,
) -> tuple[int, RunResult | None]:
    """The team version of investigate(): same inputs, same saved shape, kind
    `team_investigation`. Returns (run_id, result); the result's counts cover the whole team.

    Pass `run_id` when the run row was already created, as the API does (T38)."""
    subject, row = load_subject(engine, subject_type, subject_id)
    store = RunStore(engine)
    if run_id is None:
        run_id = store.start_run("team_investigation", trigger, subject)
    budget = budget or Budget()

    def save_step(step):
        store.add_step(run_id, step)
        if on_step:
            on_step(step)

    team = Team(
        chat,
        InvestigatorTools(engine, embedder_factory, subject.product_id),
        task_text(subject, row),
        budget,
        save_step,
        sql_runner,
        search=embedder_factory is not None,
    )
    try:
        result = run_agent(
            team.coordinator_chat,
            COORDINATOR_INSTRUCTIONS,
            team.subject_text,
            team.coordinator_tools(),
            replace(COORDINATOR_LIMITS, seconds=max(10.0, budget.deadline - budget.clock())),
            agent="coordinator",
            on_step=save_step,
        )
        result = replace(
            result,
            model_calls=budget.used,
            tool_calls=result.tool_calls + team.helper_tool_calls,
        )
        if result.result:
            store.save_investigation(run_id, subject, result.result)
        store.finish_run(run_id, result)
        return run_id, result
    except Exception as error:
        store.fail_run(run_id, f"{type(error).__name__}: {error}")
        return run_id, None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Investigate one subject with the team.")
    parser.add_argument("subject_type", choices=["alert", "risk_score", "finding"])
    parser.add_argument("subject_id")
    parser.add_argument("--no-sql", action="store_true", help="do not give the team run_sql")
    args = parser.parse_args(argv)
    load_dotenv()
    from shrink.agent.sql import SqlRunner
    from shrink.db.connection import make_engine

    started = time.monotonic()
    run_id, result = investigate_team(
        make_engine(),
        args.subject_type,
        args.subject_id,
        DatabricksToolChat(),
        embedder_factory=default_embedder,
        sql_runner=None if args.no_sql else SqlRunner(),
        on_step=lambda s: print(
            f"  {s.agent:11} round {s.round}: {s.kind:9} {s.tool_name or '':16} "
            f"{(s.reason or '')[:70]}{' -> ' + s.result_summary if s.result_summary else ''}"
        ),
    )
    print(f"run {run_id}, {time.monotonic() - started:.0f} s")
    print(to_json(result) if result else "failed outside the loop; see agent_runs.error")


if __name__ == "__main__":
    main()

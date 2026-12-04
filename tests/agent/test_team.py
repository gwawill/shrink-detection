"""Tests for the investigation team (T29), with the fake model and an in-memory database.

The fake model plays every agent in turn: each scripted reply goes to whichever agent asks
next, in the order the team runs (coordinator, specialists, critic, coordinator, ...).
"""

from sqlalchemy import select
from sqlalchemy.orm import Session
from test_investigator import CASE, engine  # noqa: F401  (engine is a pytest fixture)

from shrink.agent import investigate, team
from shrink.agent.batch import run_batch
from shrink.agent.fake import FakeChat, call, calls
from shrink.agent.sql_check import check_sql
from shrink.agent.team import Budget, investigate_team
from shrink.db.models import AgentRun, AgentStep, Investigation

TEAM_CASE = {**CASE, "evidence": ["15 units missing [step 1]"]}


def brief(verdict, step=1, confidence="medium"):
    return call(
        "submit_brief",
        verdict=verdict,
        claim=f"This {verdict.replace('_', ' ')} my pattern.",
        evidence=[f"evidence [step {step}]"],
        confidence=confidence,
        reason="done",
    )


def review(*objections):
    return call(
        "submit_review",
        objections=[{"specialist": who, "objection": what} for who, what in objections],
        reason="checked",
    )


def debate_script():
    return [
        call("ask_specialists", specialists=["theft", "receiving"], reason="night losses?"),
        call("stock_gaps", warehouse_id="W3", product_id="P153", reason="gaps"),  # theft
        brief("fits"),  # theft
        brief("does_not_fit"),  # receiving
        review(("theft", "Only 15 units over a month; is that really theft?")),  # critic
        # The coordinator sends objection 1 twice in one round: only the first may run.
        calls(
            ("send_objection", {"number": 1, "reason": "it matters"}),
            ("send_objection", {"number": 1, "reason": "again"}),
        ),
        brief("unclear", confidence="low"),  # theft's one reply
        call("submit_case", **TEAM_CASE, objections_answered="Theft lowered to unclear."),
    ]


def test_a_full_team_run_with_one_debate_round(engine):  # noqa: F811
    chat = FakeChat(debate_script())
    run_id, result = investigate_team(engine, "risk_score", "W3:P000", chat, trigger="batch")
    assert result.status == "finished"
    assert result.model_calls == 8  # every agent's calls, not just the coordinator's

    with Session(engine) as session:
        run = session.get(AgentRun, run_id)
        steps = session.scalars(select(AgentStep).order_by(AgentStep.step_id)).all()
        case = session.get(Investigation, run_id)
    assert run.kind == "team_investigation"
    assert {s.agent for s in steps} == {"coordinator", "theft", "receiving", "critic"}
    assert case.objections_answered == "Theft lowered to unclear."

    # The second send_objection was refused, and the coordinator was told why.
    refused = [s for s in steps if s.kind == "error" and s.tool_name == "send_objection"]
    assert len(refused) == 1 and "one reply only" in refused[0].result_summary
    # The critic saw both briefs; the coordinator saw the reply.
    critic_task = chat.sent[4]["messages"][1]["content"]
    assert "theft: fits" in critic_task and "receiving: does_not_fit" in critic_task
    assert "theft: unclear, low confidence" in chat.sent[7]["messages"][-2]["content"]


def test_no_objections_means_no_debate(engine):  # noqa: F811
    chat = FakeChat(
        [
            call("ask_specialists", specialists=["writeoffs"], reason="one employee?"),
            brief("does_not_fit"),
            review(),
            call("submit_case", **{**TEAM_CASE, "evidence": ["x [step 1]"]}),
        ]
    )
    # The specialist looks something up first, so the [step 1] its brief cites exists.
    chat.replies.insert(1, call("list_findings", employee_id="EMP010", reason="check"))
    _, result = investigate_team(engine, "finding", "P-EMP010-writeoffs", chat)
    assert result.status == "finished"
    assert "raised no objections" in chat.sent[-1]["messages"][-1]["content"]


def test_specialists_are_asked_once_only(engine):  # noqa: F811
    chat = FakeChat(
        [
            call("ask_specialists", specialists=["transfers"], reason="first"),
            call("list_findings", pattern="transfer_mismatch", reason="look"),
            brief("fits"),
            review(),
            call("ask_specialists", specialists=["theft"], reason="again?"),
            call("submit_case", **TEAM_CASE, objections_answered="none raised"),
        ]
    )
    _, result = investigate_team(engine, "finding", "P-W1-W4-transfers", chat)
    assert result.status == "finished"
    assert "already asked" in chat.sent[-1]["messages"][-1]["content"]


def test_the_case_must_say_how_objections_were_settled(engine):  # noqa: F811
    script = debate_script()
    script[-1] = call("submit_case", **TEAM_CASE)  # no objections_answered
    script.append(call("submit_case", **TEAM_CASE, objections_answered="Kept, with low conf."))
    chat = FakeChat(script)
    _, result = investigate_team(engine, "risk_score", "W3:P000", chat)
    assert result.status == "finished"
    assert "objections_answered" in chat.sent[-1]["messages"][-1]["content"]


def test_a_specialist_is_skipped_when_the_budget_runs_out(engine):  # noqa: F811
    # 10 calls in all. After its first call the coordinator keeps 6 more for itself, which
    # leaves 3: enough for one specialist (it uses 2), then too few for the second.
    chat = FakeChat(
        [
            call("ask_specialists", specialists=["theft", "receiving"], reason="both"),
            call("stock_gaps", warehouse_id="W3", product_id="P153", reason="gaps"),
            brief("fits"),
            call("submit_case", **TEAM_CASE, objections_answered="none raised"),
        ]
    )
    _, result = investigate_team(
        engine, "risk_score", "W3:P000", chat, budget=Budget(model_calls=10)
    )
    assert result.status == "finished"
    briefs = chat.sent[3]["messages"][-1]["content"]
    assert "receiving: no brief (skipped: the team's budget ran out)" in briefs
    assert result.model_calls <= 10


def test_batch_can_run_the_team(engine):  # noqa: F811
    script = []
    for _ in range(7):  # the 7 batch subjects in the test data
        script += [
            call("ask_specialists", specialists=["theft"], reason="look"),
            call("stock_gaps", warehouse_id="W3", product_id="P153", reason="gaps"),
            brief("fits", step=1),
            review(),
            call("submit_case", **TEAM_CASE, objections_answered="none raised"),
        ]
    items = run_batch(engine, FakeChat(script), log=lambda _: None, mode="team")
    assert len(items) == 7 and all(item.status == "finished" for item in items)
    with Session(engine) as session:
        kinds = set(session.scalars(select(AgentRun.kind)))
    assert kinds == {"team_investigation"}


def test_every_agent_judges_the_product_not_its_warehouse():
    """T73: a clean product at a warehouse with a known fraudster must not be blamed on them.
    The investigator, every specialist, the critic and the coordinator all get the rule."""
    prompts = {
        "investigator": investigate.INSTRUCTIONS,
        **{name: team.specialist_instructions(name) for name in team.SPECIALISTS},
        "critic": team.CRITIC_INSTRUCTIONS,
        "coordinator": team.COORDINATOR_INSTRUCTIONS,
    }
    for name, prompt in prompts.items():
        assert investigate.PRODUCT_RULE in prompt, f"the {name} prompt lacks the product rule"
    assert "only on the warehouse's notes or findings" in team.CRITIC_INSTRUCTIONS


def test_the_product_rule_looks_beyond_30_days_with_a_query_that_is_allowed():
    """T73: S2 can leave nothing in the last 30 days, so the rule sends agents with run_sql to
    the product's whole history. Its example query must pass the SQL safety check."""
    rule = investigate.PRODUCT_RULE
    assert "last 30 days" in rule and "run_sql" in rule
    example = rule[rule.index("SELECT") : rule.index("GROUP BY employee_id") + 20]
    check_sql(" ".join(example.split()))  # raises ValueError if refused

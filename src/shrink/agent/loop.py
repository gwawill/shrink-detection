"""The agent loop: one function that runs any agent (specs/agent.md, section 1.1).

    ask the model -> it asks for tools -> run them -> add the results -> ask again ...

The loop stops when the agent calls its **finishing tool** (for example `submit_case`), whose
arguments are the agent's result. It also stops when the agent hits one of its limits, or when it
answers in plain text twice instead of using a tool.

Every agent in the project (the investigator, the six team roles, the explorer) is this same
function, called with different instructions, tools and limits.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from shrink.agent.client import ChatModel, Reply, ToolCall

MAX_RESULT_CHARS = 1500  # NFR-8: the most of one tool result the model ever sees
SUMMARY_CHARS = 200  # how much of a result the timeline shows by default

REASON_PROPERTY = {
    "type": "string",
    "description": "One short sentence saying why you are calling this tool.",
}


@dataclass
class ToolOutput:
    """What a tool hands back. `rows` and `summary` are for the timeline, not the model."""

    text: str
    rows: int | None = None
    summary: str | None = None
    # T73: True when the result shows stock missing (stock_gaps with a positive gap). The
    # product-link check uses it; other tools leave it False.
    shows_loss: bool = False
    # T73: when only part of the result is about the subject product (list_findings also shows
    # the warehouse's employee and dock findings), that part. None means all of `text`.
    own_text: str | None = None


@dataclass
class Tool:
    """One tool an agent may ask for.

    `parameters` describes the tool's values in JSON Schema, the format the model reads, for
    example {"warehouse_id": {"type": "string", "description": "..."}}. Every tool also gets a
    required `reason` value automatically, which is what the timeline shows.

    `run` receives the values as keyword arguments (without `reason`). For an ordinary tool it
    returns a ToolOutput or plain text. For the finishing tool it is optional: if given, it checks
    the result and raises ValueError to send the agent back to fix it.
    """

    name: str
    description: str
    parameters: dict[str, dict[str, Any]] = field(default_factory=dict)
    required: list[str] = field(default_factory=list)
    run: Callable[..., ToolOutput | str | None] | None = None
    finishing: bool = False

    def schema(self) -> dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": {
                    "type": "object",
                    "properties": {**self.parameters, "reason": REASON_PROPERTY},
                    "required": [*self.required, "reason"],
                },
            },
        }


@dataclass
class Limits:
    """NFR-8: the most one agent may do in one run."""

    rounds: int
    tool_calls: int
    model_calls: int  # includes the final "please finish now" call
    seconds: float

    def __post_init__(self):
        if self.model_calls < 2:
            raise ValueError("model_calls must be at least 2: one to work, one to finish")


@dataclass
class Step:
    """One line of the timeline. Saved to Supabase by store.py (T25)."""

    agent: str
    round: int
    kind: str  # tool_call, result, reminder or error
    tool_name: str | None = None
    arguments: dict[str, Any] | None = None
    reason: str | None = None
    result_summary: str | None = None
    result_rows: int | None = None


@dataclass
class RunResult:
    status: str  # finished, unfinished or failed
    result: dict[str, Any] | None  # the finishing tool's values, without `reason`
    stop_reason: str  # in plain words, for example "round limit (8)"
    rounds: int
    tool_calls: int
    model_calls: int
    steps: list[Step]
    error: str | None = None


def _cut(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 9].rstrip() + " … (cut)"


def _check_required(tool: Tool, call: ToolCall) -> None:
    """Raise ValueError if the model's values cannot be used."""
    if call.parse_error:
        raise ValueError(f"the values were not valid JSON ({call.parse_error})")
    missing = [name for name in [*tool.required, "reason"] if name not in call.arguments]
    if missing:
        raise ValueError(f"missing required value(s): {', '.join(missing)}")


def run_agent(
    chat: ChatModel,
    instructions: str,
    task: str,
    tools: list[Tool],
    limits: Limits,
    agent: str = "agent",
    on_step: Callable[[Step], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> RunResult:
    finishers = [tool for tool in tools if tool.finishing]
    if len(finishers) != 1:
        raise ValueError("an agent needs exactly one finishing tool")
    finisher = finishers[0]
    by_name = {tool.name: tool for tool in tools}
    schemas = [tool.schema() for tool in tools]

    messages: list[dict[str, Any]] = [
        {"role": "system", "content": instructions},
        {"role": "user", "content": task},
    ]
    steps: list[Step] = []
    counts = {"rounds": 0, "tool_calls": 0, "model_calls": 0}
    started = clock()
    reminded = False

    def record(step: Step) -> None:
        steps.append(step)
        if on_step:
            on_step(step)

    def done(status, result, stop_reason, error=None) -> RunResult:
        return RunResult(status, result, stop_reason, steps=steps, error=error, **counts)

    def ask(tool_list, tool_choice="auto") -> Reply:
        """Call the model, retrying once. A second failure is raised to the caller.

        Both tries are counted, because both use the model budget (NFR-11).
        """
        for attempt in (1, 2):
            counts["model_calls"] += 1
            try:
                return chat(messages, tool_list, tool_choice)
            except Exception:
                if attempt == 2:
                    raise
        raise AssertionError("unreachable")

    def finish(call: ToolCall, round_no: int) -> dict[str, Any]:
        """Check the finishing tool's values; return the result, or raise ValueError."""
        _check_required(finisher, call)
        values = {k: v for k, v in call.arguments.items() if k != "reason"}
        if finisher.run:
            finisher.run(**values)
        record(Step(agent, round_no, "result", finisher.name, values, call.arguments.get("reason")))
        return values

    def limit_reached() -> str | None:
        if counts["rounds"] >= limits.rounds:
            return f"round limit ({limits.rounds})"
        if counts["tool_calls"] >= limits.tool_calls:
            return f"tool-call limit ({limits.tool_calls})"
        if counts["model_calls"] >= limits.model_calls - 1:  # keep one call for finishing
            return f"model-call limit ({limits.model_calls})"
        if clock() - started >= limits.seconds:
            return f"time limit ({limits.seconds:g} s)"
        return None

    while (stop := limit_reached()) is None:
        counts["rounds"] += 1
        round_no = counts["rounds"]
        try:
            reply = ask(schemas)
        except Exception as error:
            return done("failed", None, "the model call failed twice", f"{error}")

        if not reply.tool_calls:
            if reminded:
                return done("unfinished", None, "answered in plain text twice")
            reminded = True
            record(Step(agent, round_no, "reminder", result_summary=_cut(reply.text or "", 200)))
            messages.append(reply.as_message())
            messages.append(
                {
                    "role": "user",
                    "content": "Please carry on by calling one of your tools. When you have "
                    f"enough evidence, call {finisher.name}.",
                }
            )
            continue

        messages.append(reply.as_message())
        for call in reply.tool_calls:
            # Every tool call must get exactly one answer in the conversation, even if we
            # refuse to run it; otherwise the model endpoint rejects the next request.
            tool = by_name.get(call.name)
            if tool is finisher:
                try:
                    return done("finished", finish(call, round_no), "finished")
                except ValueError as error:
                    answer = f"Error: {error}. Fix it and call {finisher.name} again."
                    record(
                        Step(
                            agent,
                            round_no,
                            "error",
                            call.name,
                            call.arguments,
                            call.arguments.get("reason"),
                            answer,
                        )
                    )
            elif counts["tool_calls"] >= limits.tool_calls:
                answer = "Not run: you have used all your tool calls."
            elif tool is None:
                counts["tool_calls"] += 1
                answer = f"Error: there is no tool called {call.name!r}."
                record(Step(agent, round_no, "error", call.name, call.arguments, None, answer))
            else:
                counts["tool_calls"] += 1
                answer = _run_tool(tool, call, agent, round_no, record)
            messages.append({"role": "tool", "tool_call_id": call.id, "content": answer})

    # A limit was hit: one last chance to hand in what it has, with only the finishing tool.
    messages.append(
        {
            "role": "user",
            "content": f"You have reached your {stop}. Call {finisher.name} now with what you "
            "have found so far. Say clearly what you could not check.",
        }
    )
    try:
        reply = ask([finisher.schema()], {"type": "function", "function": {"name": finisher.name}})
    except Exception as error:
        return done("failed", None, f"{stop}; then the model call failed twice", f"{error}")
    for call in reply.tool_calls:
        if call.name == finisher.name:
            try:
                return done("unfinished", finish(call, counts["rounds"]), stop)
            except ValueError as error:
                return done("unfinished", None, f"{stop}; the final result was invalid ({error})")
    return done("unfinished", None, f"{stop}; no final result")


def _run_tool(tool: Tool, call: ToolCall, agent: str, round_no: int, record) -> str:
    """Run one ordinary tool and return the text the model sees. Errors become text too."""
    reason = call.arguments.get("reason")
    try:
        _check_required(tool, call)
        values = {k: v for k, v in call.arguments.items() if k != "reason"}
        output = tool.run(**values) if tool.run else None
    except Exception as error:  # a tool error is handed to the model, not raised
        answer = f"Error: {error}"
        record(Step(agent, round_no, "error", tool.name, call.arguments, reason, answer))
        return answer
    if not isinstance(output, ToolOutput):
        output = ToolOutput("" if output is None else str(output))
    text = _cut(output.text or "(no result)", MAX_RESULT_CHARS)
    record(
        Step(
            agent,
            round_no,
            "tool_call",
            tool.name,
            {k: v for k, v in call.arguments.items() if k != "reason"},
            reason,
            output.summary or _cut(text, SUMMARY_CHARS),
            output.rows,
        )
    )
    return text


def to_json(result: RunResult) -> str:
    """A readable dump of a run, for printing."""
    return json.dumps(
        {
            "status": result.status,
            "stop_reason": result.stop_reason,
            "rounds": result.rounds,
            "tool_calls": result.tool_calls,
            "model_calls": result.model_calls,
            "result": result.result,
            "error": result.error,
        },
        indent=2,
        default=str,
    )

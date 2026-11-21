"""Tests for the agent loop and the chat client's parsing, with a fake model (T24)."""

import pytest

from shrink.agent.client import parse_reply
from shrink.agent.fake import FakeChat, broken_call, call, calls, text
from shrink.agent.loop import MAX_RESULT_CHARS, Limits, Tool, ToolOutput, run_agent

ROOMY = Limits(rounds=8, tool_calls=12, model_calls=10, seconds=120)


def make_tools(log=None, finish_check=None):
    def gaps(warehouse_id):
        if log is not None:
            log.append(warehouse_id)
        return ToolOutput(f"{warehouse_id}: 41 units missing", rows=3, summary="41 missing")

    return [
        Tool(
            "stock_gaps",
            "Stock gaps for a warehouse.",
            {"warehouse_id": {"type": "string"}},
            required=["warehouse_id"],
            run=gaps,
        ),
        Tool(
            "submit_case",
            "Finish with the case.",
            {"likely_cause": {"type": "string"}},
            required=["likely_cause"],
            run=finish_check,
            finishing=True,
        ),
    ]


def run(replies, limits=ROOMY, **kwargs):
    chat = FakeChat(replies)
    result = run_agent(chat, "You investigate.", "Look at W3.", make_tools(**kwargs), limits)
    return result, chat


def test_every_tool_gets_a_required_reason():
    schema = make_tools()[0].schema()["function"]["parameters"]
    assert "reason" in schema["properties"]
    assert schema["required"] == ["warehouse_id", "reason"]


def test_runs_tools_then_stops_on_the_finishing_tool():
    log = []
    result, chat = run(
        [
            call("stock_gaps", warehouse_id="W3", reason="see the gaps"),
            call("submit_case", likely_cause="night theft", reason="enough evidence"),
        ],
        log=log,
    )
    assert result.status == "finished"
    assert result.result == {"likely_cause": "night theft"}
    assert log == ["W3"]
    assert (result.rounds, result.tool_calls, result.model_calls) == (2, 1, 2)
    first, last = result.steps
    assert (first.kind, first.reason, first.result_summary, first.result_rows) == (
        "tool_call",
        "see the gaps",
        "41 missing",
        3,
    )
    assert last.kind == "result"
    # The tool's answer reached the model, linked to the call it answers.
    tool_message = chat.sent[1]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert tool_message["content"] == "W3: 41 units missing"


def test_several_tool_calls_in_one_round_are_all_answered():
    result, chat = run(
        [
            calls(
                ("stock_gaps", {"warehouse_id": "W1", "reason": "a"}),
                ("stock_gaps", {"warehouse_id": "W2", "reason": "b"}),
            ),
            call("submit_case", likely_cause="x", reason="done"),
        ]
    )
    assert result.tool_calls == 2
    answers = [m for m in chat.sent[1]["messages"] if m["role"] == "tool"]
    assert [m["content"] for m in answers] == ["W1: 41 units missing", "W2: 41 units missing"]


def test_round_limit_then_one_forced_finishing_call():
    looping = [call("stock_gaps", warehouse_id="W3", reason="again")] * 3
    final = call("submit_case", likely_cause="partly checked", reason="limit")
    result, chat = run([*looping, final], limits=Limits(3, 12, 10, 120))
    assert result.status == "unfinished"
    assert result.stop_reason == "round limit (3)"
    assert result.result == {"likely_cause": "partly checked"}
    assert result.model_calls == 4
    # The last call offered only the finishing tool, and forced the model to use it.
    assert chat.sent[-1]["tools"] == ["submit_case"]
    assert chat.sent[-1]["tool_choice"]["function"]["name"] == "submit_case"


def test_tool_call_limit_refuses_extra_calls():
    many = calls(*[("stock_gaps", {"warehouse_id": f"W{i}", "reason": "r"}) for i in range(4)])
    final = call("submit_case", likely_cause="x", reason="limit")
    log = []
    result, chat = run([many, final], limits=Limits(8, 2, 10, 120), log=log)
    assert log == ["W0", "W1"]  # only two tools really ran
    assert result.tool_calls == 2
    assert result.stop_reason == "tool-call limit (2)"
    refused = [m["content"] for m in chat.sent[-1]["messages"] if m["role"] == "tool"]
    assert refused[2:] == ["Not run: you have used all your tool calls."] * 2


def test_model_call_limit_keeps_one_call_for_finishing():
    looping = [call("stock_gaps", warehouse_id="W3", reason="r")] * 2
    final = call("submit_case", likely_cause="x", reason="limit")
    result, _ = run([*looping, final], limits=Limits(8, 12, 3, 120))
    assert result.stop_reason == "model-call limit (3)"
    assert result.model_calls == 3


def test_time_limit():
    ticks = iter([0, 10, 200, 200, 200])
    chat = FakeChat(
        [
            call("stock_gaps", warehouse_id="W3", reason="r"),
            call("submit_case", likely_cause="x", reason="time"),
        ]
    )
    result = run_agent(
        chat, "i", "t", make_tools(), Limits(8, 12, 10, 120), clock=lambda: next(ticks)
    )
    assert result.stop_reason == "time limit (120 s)"
    assert result.status == "unfinished"


def test_plain_text_gets_one_reminder_then_counts_as_unfinished():
    result, chat = run([text("I think it is theft."), text("Really, it is theft.")])
    assert result.status == "unfinished"
    assert result.stop_reason == "answered in plain text twice"
    assert [s.kind for s in result.steps] == ["reminder"]
    assert "submit_case" in chat.sent[1]["messages"][-1]["content"]


def test_plain_text_once_then_back_to_work():
    result, _ = run([text("Hmm."), call("submit_case", likely_cause="x", reason="done")])
    assert result.status == "finished"


@pytest.mark.parametrize(
    "bad_reply, expected",
    [
        (call("no_such_tool", reason="r"), "no tool called 'no_such_tool'"),
        (call("stock_gaps", reason="forgot the warehouse"), "missing required value(s)"),
        (broken_call("stock_gaps", '{"warehouse_id": '), "not valid JSON"),
    ],
)
def test_bad_tool_calls_are_handed_back_not_raised(bad_reply, expected):
    result, chat = run([bad_reply, call("submit_case", likely_cause="x", reason="done")])
    assert result.status == "finished"
    assert result.steps[0].kind == "error"
    assert expected in chat.sent[1]["messages"][-1]["content"]


def test_a_tool_that_crashes_is_handed_back():
    def boom(warehouse_id):
        raise RuntimeError("database is asleep")

    tools = make_tools()
    tools[0].run = boom
    chat = FakeChat(
        [
            call("stock_gaps", warehouse_id="W3", reason="r"),
            call("submit_case", likely_cause="x", reason="done"),
        ]
    )
    result = run_agent(chat, "i", "t", tools, ROOMY)
    assert result.status == "finished"
    assert "database is asleep" in chat.sent[1]["messages"][-1]["content"]


def test_finishing_check_can_send_the_agent_back():
    def must_name_a_cause(likely_cause):
        if not likely_cause.strip():
            raise ValueError("likely_cause is empty")

    result, chat = run(
        [
            call("submit_case", likely_cause=" ", reason="done?"),
            call("submit_case", likely_cause="dock errors", reason="fixed"),
        ],
        finish_check=must_name_a_cause,
    )
    assert result.status == "finished"
    assert result.result == {"likely_cause": "dock errors"}
    assert "likely_cause is empty" in chat.sent[1]["messages"][-1]["content"]


def test_long_results_are_cut():
    tools = make_tools()
    tools[0].run = lambda warehouse_id: "x" * 5000
    chat = FakeChat(
        [
            call("stock_gaps", warehouse_id="W3", reason="r"),
            call("submit_case", likely_cause="x", reason="done"),
        ]
    )
    run_agent(chat, "i", "t", tools, ROOMY)
    seen = chat.sent[1]["messages"][-1]["content"]
    assert len(seen) <= MAX_RESULT_CHARS
    assert seen.endswith("(cut)")


def test_one_model_failure_is_retried_two_fail_the_run():
    retried, _ = run([RuntimeError("busy"), call("submit_case", likely_cause="x", reason="done")])
    assert retried.status == "finished"
    assert retried.model_calls == 2

    failed, _ = run([RuntimeError("busy"), RuntimeError("still busy")])
    assert failed.status == "failed"
    assert "still busy" in failed.error


def test_steps_are_reported_as_they_happen():
    seen = []
    chat = FakeChat(
        [
            call("stock_gaps", warehouse_id="W3", reason="r"),
            call("submit_case", likely_cause="x", reason="done"),
        ]
    )
    run_agent(chat, "i", "t", make_tools(), ROOMY, agent="investigator", on_step=seen.append)
    assert [(s.agent, s.kind) for s in seen] == [
        ("investigator", "tool_call"),
        ("investigator", "result"),
    ]


def test_an_agent_needs_exactly_one_finishing_tool():
    with pytest.raises(ValueError, match="exactly one finishing tool"):
        run_agent(FakeChat([]), "i", "t", make_tools()[:1], ROOMY)


def test_limits_keep_a_call_for_finishing():
    with pytest.raises(ValueError):
        Limits(rounds=8, tool_calls=12, model_calls=1, seconds=60)


def test_parse_reply_reads_a_real_databricks_response():
    # Shape copied from a real Llama 3.3 reply on Free Edition (T24 probe).
    response = {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_68f0",
                            "type": "function",
                            "function": {
                                "name": "get_weather",
                                "arguments": '{"city": "Paris", "reason": "user inquiry"}',
                            },
                        }
                    ],
                },
                "finish_reason": "tool_calls",
            }
        ],
        "usage": {"prompt_tokens": 709, "completion_tokens": 20},
    }
    reply = parse_reply(response)
    assert reply.text is None
    assert reply.tool_calls[0].name == "get_weather"
    assert reply.tool_calls[0].arguments == {"city": "Paris", "reason": "user inquiry"}
    assert reply.usage["prompt_tokens"] == 709
    message = reply.as_message()
    assert message["tool_calls"][0]["function"]["arguments"] == (
        '{"city": "Paris", "reason": "user inquiry"}'
    )


def test_parse_reply_keeps_broken_json_with_its_error():
    response = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [{"id": "c", "function": {"name": "f", "arguments": "{oops"}}],
                }
            }
        ]
    }
    bad = parse_reply(response).tool_calls[0]
    assert bad.arguments == {}
    assert bad.raw_arguments == "{oops"
    assert bad.parse_error

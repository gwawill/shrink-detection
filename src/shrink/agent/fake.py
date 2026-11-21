"""A fake model for tests: it plays back replies we script in advance (NFR-10).

    chat = FakeChat([
        call("stock_gaps", warehouse_id="W3", reason="see the gaps"),
        call("submit_case", likely_cause="night theft", reason="done"),
    ])

Each time the loop asks the fake model for a reply, it hands back the next one in the list. It
also records what it was sent, so a test can check what the loop told the model.
"""

import itertools
import json
from typing import Any

from shrink.agent.client import Reply, ToolCall

_ids = itertools.count(1)


def call(name: str, **arguments: Any) -> Reply:
    """A reply that asks for one tool."""
    return calls((name, arguments))


def calls(*requests: tuple[str, dict[str, Any]]) -> Reply:
    """A reply that asks for several tools in one round."""
    return Reply(
        None,
        [
            ToolCall(f"call_{next(_ids)}", name, dict(args), json.dumps(args))
            for name, args in requests
        ],
    )


def broken_call(name: str, raw_arguments: str) -> Reply:
    """A reply whose values are not valid JSON, as a real model sometimes writes."""
    return Reply(None, [ToolCall(f"call_{next(_ids)}", name, {}, raw_arguments, "bad JSON")])


def text(content: str) -> Reply:
    """A reply in plain text, with no tool call."""
    return Reply(content)


class FakeChat:
    def __init__(self, replies: list[Reply | Exception]):
        self.replies = list(replies)
        self.sent: list[dict[str, Any]] = []  # one entry per call: messages, tools, tool_choice

    def __call__(self, messages, tools, tool_choice="auto") -> Reply:
        self.sent.append(
            {
                "messages": [dict(m) for m in messages],
                "tools": [t["function"]["name"] for t in tools],
                "tool_choice": tool_choice,
            }
        )
        if not self.replies:
            raise AssertionError("the fake model ran out of scripted replies")
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

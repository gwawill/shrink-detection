"""Chat with tools: send a whole conversation to Llama 3.3 on Databricks, get text or tool calls.

The question box's `DatabricksChat` (src/shrink/rag/llm.py) sends one system and one user
message and gets text back. An agent needs more: the whole conversation so far, plus the list of
tools it may ask for. So this client posts straight to the model's `/invocations` address, in
the same message format OpenAI uses, through the `databricks-sdk` login we already have.

A **tool call** in the reply looks like this:

    {"id": "call_1", "type": "function",
     "function": {"name": "stock_gaps", "arguments": "{\"warehouse_id\": \"W3\"}"}}

Note that `arguments` arrives as a JSON *string*, which we turn into a dict. If the model writes
broken JSON, we keep the raw text and the error, so the loop can tell the model what went wrong.
"""

import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from databricks.sdk import WorkspaceClient
from dotenv import load_dotenv

from shrink.rag.llm import CHAT_MODEL


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]  # empty when the JSON could not be read
    raw_arguments: str = ""
    parse_error: str | None = None


@dataclass
class Reply:
    """One answer from the model: some text, some tool calls, or both."""

    text: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)

    def as_message(self) -> dict[str, Any]:
        """This reply as an `assistant` message, to add to the conversation."""
        message: dict[str, Any] = {"role": "assistant", "content": self.text}
        if self.tool_calls:
            message["tool_calls"] = [
                {
                    "id": call.id,
                    "type": "function",
                    "function": {
                        "name": call.name,
                        "arguments": call.raw_arguments or json.dumps(call.arguments),
                    },
                }
                for call in self.tool_calls
            ]
        return message


class ChatModel(Protocol):
    """Anything that can be called like this. The real client and the fake one both can."""

    def __call__(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tool_choice: str | dict[str, Any] = "auto",
    ) -> Reply: ...


def parse_tool_call(raw: dict[str, Any]) -> ToolCall:
    function = raw.get("function", {})
    text = function.get("arguments") or "{}"
    try:
        arguments = json.loads(text) if isinstance(text, str) else dict(text)
        if not isinstance(arguments, dict):
            raise ValueError("the arguments must be a JSON object")
        return ToolCall(raw.get("id", ""), function.get("name", ""), arguments, text)
    except ValueError as error:  # json.JSONDecodeError is a kind of ValueError
        return ToolCall(raw.get("id", ""), function.get("name", ""), {}, text, str(error))


def parse_reply(response: dict[str, Any]) -> Reply:
    message = response["choices"][0]["message"]
    calls = [parse_tool_call(raw) for raw in message.get("tool_calls") or []]
    return Reply(message.get("content"), calls, response.get("usage") or {})


class DatabricksToolChat:
    """The real model: Llama 3.3 70B hosted on Databricks Free Edition."""

    def __init__(
        self,
        model: str = CHAT_MODEL,
        client: WorkspaceClient | None = None,
        max_tokens: int = 800,
        temperature: float = 0.0,
    ):
        load_dotenv()
        self.model = model
        self.client = client or WorkspaceClient()
        self.max_tokens = max_tokens
        # 0 means "always pick the most likely reply", so the same run behaves the same way.
        self.temperature = temperature

    def __call__(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        tool_choice: str | dict[str, Any] = "auto",
    ) -> Reply:
        response = self.client.api_client.do(
            "POST",
            f"/serving-endpoints/{self.model}/invocations",
            body={
                "messages": messages,
                "tools": tools,
                "tool_choice": tool_choice,
                "max_tokens": self.max_tokens,
                "temperature": self.temperature,
            },
        )
        return parse_reply(response)

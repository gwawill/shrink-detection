"""Talk to the chat model hosted on Databricks Free Edition (Llama 3.3 70B).

It uses the same Databricks login as everything else (DATABRICKS_HOST and DATABRICKS_TOKEN in
.env), so no extra account or key is needed.
"""

from databricks.sdk import WorkspaceClient
from databricks.sdk.service.serving import ChatMessage, ChatMessageRole
from dotenv import load_dotenv

CHAT_MODEL = "databricks-meta-llama-3-3-70b-instruct"

_ROLES = {
    "system": ChatMessageRole.SYSTEM,
    "user": ChatMessageRole.USER,
    "assistant": ChatMessageRole.ASSISTANT,
}


class DatabricksChat:
    """A callable: `chat(system, user)` returns the model's reply as text."""

    def __init__(self, model: str = CHAT_MODEL, client: WorkspaceClient | None = None):
        load_dotenv()
        self.model = model
        self.client = client or WorkspaceClient()

    def __call__(self, system: str, user: str, max_tokens: int = 400, temperature: float = 0.7):
        response = self.client.serving_endpoints.query(
            name=self.model,
            messages=[
                ChatMessage(role=_ROLES["system"], content=system),
                ChatMessage(role=_ROLES["user"], content=user),
            ],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        return response.choices[0].message.content.strip()

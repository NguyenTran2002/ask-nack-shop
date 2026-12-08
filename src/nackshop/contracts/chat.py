"""One turn of the conversation history the client sends with a chat request."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator


class ChatMessage(BaseModel):
    """`citations` are the product IDs an earlier answer cited. They come from the client, so they
    are untrusted: the model must re-fetch a product before citing it again."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str
    citations: list[str] = Field(default_factory=list, max_length=20)

    @model_validator(mode="after")
    def _only_answers_cite(self) -> Self:
        if self.role == "user" and self.citations:
            raise ValueError("citations belong to assistant messages")
        return self

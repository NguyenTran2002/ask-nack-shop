"""One turn of the conversation history the client sends with a chat request."""

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

MessageKind = Literal["text", "partners", "checkout"]


class ChatMessage(BaseModel):
    """`citations` are the product IDs an earlier answer cited. They come from the client, so they
    are untrusted: the model must re-fetch a product before citing it again."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str
    citations: list[str] = Field(default_factory=list, max_length=20)
    # "partners" and "checkout" are a pressed button: an empty user message the model sees as
    # "(The shopper pressed Partners.)" or "(The shopper pressed Checkout.)"
    kind: MessageKind = "text"

    @model_validator(mode="after")
    def _only_answers_cite(self) -> Self:
        if self.role == "user" and self.citations:
            raise ValueError("citations belong to assistant messages")
        return self

    @model_validator(mode="after")
    def _pressed_turns_are_empty_user_messages(self) -> Self:
        if self.kind != "text" and (self.role != "user" or self.content != ""):
            raise ValueError("a pressed kind is a user message with empty content")
        return self

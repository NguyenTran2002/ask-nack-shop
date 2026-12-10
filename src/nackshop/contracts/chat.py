"""One turn of the conversation history the client sends with a chat request."""

from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from nackshop.contracts.events import strip_unverified_marks

MessageKind = Literal["text", "partners", "checkout"]


class ChatMessage(BaseModel):
    """`citations` are the product IDs an earlier answer cited, each 1 to 200 characters (like
    `CartAddInput.product_id`). They come from the client, so they are untrusted: the model must
    re-fetch a product before citing it again, unless a verified record re-feeds its listing.

    `record` (an earlier answer only) is the signed turn record the server sent with that answer's
    `state` event (`nackshop.contracts.records`): the tool results its turn read, re-fed to the
    model before the answer. `photo` (an earlier typed question only) is the shopper's photo sent
    with it, base64 as `ChatRequest.photo`; this turn's photo stays in `ChatRequest.photo`. Both
    are optional and come from the client: the server verifies a record and decodes a photo, and
    drops either when it fails, never the turn. Neither counts toward the history limits (they
    have their own) and neither is logged.

    An earlier answer comes back as the shopper saw it, each figure the checks could not verify
    still wrapped in `<unverified>` tags (`nackshop.contracts.events`, F51). `content` drops the
    tags and keeps the figures, so no prompt, partner history or trace built from a message ever
    carries them."""

    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: str
    citations: list[Annotated[str, Field(min_length=1, max_length=200)]] = Field(
        default_factory=list, max_length=20
    )
    # "partners" and "checkout" are a pressed button: an empty user message the model sees as
    # "(The shopper pressed Partners.)" or "(The shopper pressed Checkout.)"
    kind: MessageKind = "text"
    record: str | None = Field(default=None, min_length=1)
    photo: str | None = Field(default=None, min_length=1)

    @field_validator("content")
    @classmethod
    def _without_unverified_marks(cls, content: str) -> str:
        return strip_unverified_marks(content)

    @model_validator(mode="after")
    def _only_answers_cite(self) -> Self:
        if self.role == "user" and self.citations:
            raise ValueError("citations belong to assistant messages")
        return self

    @model_validator(mode="after")
    def _records_on_answers_photos_on_questions(self) -> Self:
        if self.record is not None and self.role != "assistant":
            raise ValueError("a record belongs to an assistant message")
        if self.photo is not None and (self.role != "user" or self.kind != "text"):
            raise ValueError("a photo belongs to a typed user message")
        return self

    @model_validator(mode="after")
    def _pressed_turns_are_empty_user_messages(self) -> Self:
        if self.kind != "text" and (self.role != "user" or self.content != ""):
            raise ValueError("a pressed kind is a user message with empty content")
        return self

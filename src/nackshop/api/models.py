"""The request body of `/api/chat` and `/api/partners`."""

from pydantic import BaseModel, ConfigDict, Field

from nackshop.contracts.chat import ChatMessage


class ChatRequest(BaseModel):
    """`state` is the signed conversation token the last turn returned (none on the first turn).
    `photo` is standard base64, optionally with a `data:image/<type>;base64,` prefix."""

    model_config = ConfigDict(extra="forbid")

    messages: list[ChatMessage] = Field(min_length=1)
    state: str | None = None
    photo: str | None = None

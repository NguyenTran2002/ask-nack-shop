"""The chat client every model call goes through: the OpenAI SDK's shape,
`client.chat.completions.create(**kwargs) -> ChatCompletion`. OpenRouter and Roar's local server
both speak it, so production passes an `openai.OpenAI` and tests pass `ScriptedLLM`."""

from typing import Any, Protocol, runtime_checkable

from openai.types.chat import ChatCompletion


class ChatCompletions(Protocol):
    def create(self, **kwargs: Any) -> ChatCompletion: ...


class Chat(Protocol):
    @property
    def completions(self) -> ChatCompletions: ...


@runtime_checkable
class ChatClient(Protocol):
    """Anything with `.chat.completions.create(**kwargs)` returning a `ChatCompletion` (never a
    stream: callers don't pass `stream=True`). `isinstance` checks only that `.chat` exists."""

    @property
    def chat(self) -> Chat: ...

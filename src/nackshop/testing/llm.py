"""`ScriptedLLM`: the `ChatClient` contract, playing back scripted replies as real OpenAI SDK
`ChatCompletion` objects, so code written against `openai.OpenAI` runs on it unchanged."""

import copy
import json
from dataclasses import dataclass, field
from typing import Any

from openai.types import CompletionUsage
from openai.types.chat import ChatCompletion, ChatCompletionMessage
from openai.types.chat.chat_completion import Choice
from openai.types.chat.chat_completion_message_function_tool_call import (
    ChatCompletionMessageFunctionToolCall,
    Function,
)


@dataclass(frozen=True)
class ScriptedReply:
    """One model reply: text, tool calls `(name, arguments)`, or both. Arguments are sent as a
    JSON string, as the API sends them. Token counts fill the completion's `usage`."""

    content: str | None = None
    tool_calls: list[tuple[str, dict]] = field(default_factory=list)
    prompt_tokens: int = 10
    completion_tokens: int = 5


class _Completions:
    def __init__(self, owner: "ScriptedLLM"):
        self._owner = owner

    def create(self, **kwargs: Any) -> ChatCompletion:
        return self._owner._create(kwargs)


class _Chat:
    def __init__(self, owner: "ScriptedLLM"):
        self.completions = _Completions(owner)


class ScriptedLLM:
    """Plays back `replies` in order through `.chat.completions.create(**kwargs)`.

    Every call's keyword arguments are deep-copied into `.requests` (so later changes to the
    caller's message list don't rewrite history). Running out of replies raises
    `AssertionError("ScriptedLLM ran out of replies")`, which fails the test; so does
    `stream=True`, which the `ChatClient` contract rules out.
    """

    def __init__(self, replies: list[ScriptedReply]):
        self.replies = list(replies)
        self.requests: list[dict[str, Any]] = []
        self.chat = _Chat(self)

    def _create(self, kwargs: dict[str, Any]) -> ChatCompletion:
        n = len(self.requests)
        self.requests.append(copy.deepcopy(kwargs))
        if kwargs.get("stream"):
            raise AssertionError("ScriptedLLM does not stream: callers never pass stream=True")
        if n >= len(self.replies):
            raise AssertionError("ScriptedLLM ran out of replies")
        return _completion(self.replies[n], n, str(kwargs.get("model") or "scripted"))


def _completion(reply: ScriptedReply, n: int, model: str) -> ChatCompletion:
    tool_calls = [
        ChatCompletionMessageFunctionToolCall(
            id=f"call_{n}_{i}",
            type="function",
            function=Function(name=name, arguments=json.dumps(arguments)),
        )
        for i, (name, arguments) in enumerate(reply.tool_calls)
    ]
    message = ChatCompletionMessage(
        role="assistant", content=reply.content, tool_calls=tool_calls or None
    )
    return ChatCompletion(
        id=f"scripted-{n}",
        object="chat.completion",
        created=0,
        model=model,
        choices=[
            Choice(
                index=0,
                finish_reason="tool_calls" if tool_calls else "stop",
                message=message,
            )
        ],
        usage=CompletionUsage(
            prompt_tokens=reply.prompt_tokens,
            completion_tokens=reply.completion_tokens,
            total_tokens=reply.prompt_tokens + reply.completion_tokens,
        ),
    )

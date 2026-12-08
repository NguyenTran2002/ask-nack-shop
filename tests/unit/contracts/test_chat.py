"""ChatMessage: one turn of the history the client sends."""

import pytest
from pydantic import ValidationError

from nackshop.contracts.chat import ChatMessage


def test_citations_belong_to_assistant_messages_only():
    ChatMessage(role="assistant", content="a", citations=["B01MYTOKV8"])
    with pytest.raises(ValidationError):
        ChatMessage(role="user", content="q", citations=["B01MYTOKV8"])


def test_citations_default_to_empty_and_are_not_shared():
    ChatMessage(role="assistant", content="a").citations.append("x")
    assert ChatMessage(role="assistant", content="a").citations == []


def test_at_most_twenty_citations_and_no_unknown_fields():
    with pytest.raises(ValidationError):
        ChatMessage(role="assistant", content="a", citations=[f"B{n}" for n in range(21)])
    with pytest.raises(ValidationError):
        ChatMessage(role="user", content="q", extra="x")
    with pytest.raises(ValidationError):
        ChatMessage(role="system", content="q")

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


def test_each_citation_is_a_bounded_id():
    ChatMessage(role="assistant", content="a", citations=["x" * 200])
    for bad in ["", "x" * 201]:
        with pytest.raises(ValidationError):
            ChatMessage(role="assistant", content="a", citations=[bad])


def test_pressed_turns_are_empty_user_messages():
    assert ChatMessage(role="user", content="q").kind == "text"
    ChatMessage(role="user", content="", kind="checkout")
    ChatMessage(role="user", content="", kind="partners")
    for bad in [
        dict(role="assistant", content="", kind="partners"),
        dict(role="user", content="go", kind="checkout"),
        dict(role="user", content="", kind="buy"),
    ]:
        with pytest.raises(ValidationError):
            ChatMessage(**bad)

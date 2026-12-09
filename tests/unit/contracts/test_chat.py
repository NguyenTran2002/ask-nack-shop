"""ChatMessage: one turn of the history the client sends."""

import time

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


def test_an_answer_comes_back_without_its_unverified_tags():
    # The client sends an answer back as the shopper saw it, a flagged figure still in its tags
    # (F51); the message keeps the figure and drops the tags, in any spelling.
    message = ChatMessage(
        role="assistant",
        content="It is <unverified>$34.00</unverified> or <UNVERIFIED >$3</ unverified>.",
    )
    assert message.content == "It is $34.00 or $3."
    assert ChatMessage(role="user", content="<unverified/>?").content == "?"
    ChatMessage(
        role="user", content="<unverified></unverified>", kind="checkout"
    )  # empty once stripped


def test_a_tag_with_attributes_is_stripped_and_lookalikes_are_kept():
    message = ChatMessage(role="assistant", content='It is <unverified class="x">$5</unverified>.')
    assert message.content == "It is $5."
    kept = "<unverified-note> and <unverifiedx> stay"
    assert ChatMessage(role="user", content=kept).content == kept


@pytest.mark.parametrize(
    "attack",
    ["<" + " " * 200_000, "</" + " " * 200_000, "<unverified" + " " * 200_000, "< " * 100_000],
    ids=["lt-spaces", "lt-slash-spaces", "tag-spaces", "many-lt"],
)
def test_stripping_stays_linear_on_adversarial_text(attack):
    # Every message a client sends is stripped before any limit runs, so a pattern that
    # backtracks would let one request pin the CPU (the first pattern took 1.8 s on 20,000 spaces
    # and grew fourfold per doubling). Linear, this is milliseconds; the bound only catches that.
    started = time.perf_counter()
    message = ChatMessage(role="user", content=attack)
    assert time.perf_counter() - started < 1.0
    assert message.content == attack

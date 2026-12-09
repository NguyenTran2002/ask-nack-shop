"""A provider's 429 or 5xx on a model call is retried inside the metered client, so a turn
that meets one still answers, and the ledger holds one entry per answered call."""

from types import SimpleNamespace

import httpx
import openai
import pytest

from nackshop.agent.loop import INTERNAL_ERROR, run_turn
from nackshop.agent.state import ConversationState
from nackshop.contracts.chat import ChatMessage
from nackshop.ledger import metered
from nackshop.testing.llm import ScriptedReply
from nackshop.testing.services import make_kit, make_settings

ANSWER = "The Triple Eight helmet is $33.81 (2020 listing).\n<sources>B01MYTOKV8</sources>"
SEARCH = ScriptedReply(tool_calls=[("search", {"text": "skateboard helmet", "filters": {}})])


def refusing(kit, *, at: set[int], status: int = 429) -> list[dict]:
    """Makes the kit's model answer the calls numbered in `at` (0-based) with `status`; the others
    play the script. Returns every call's arguments."""
    scripted, calls = kit.llm, []
    cls = {429: openai.RateLimitError, 400: openai.BadRequestError}[status]

    def create(**kwargs):
        calls.append(kwargs)
        if len(calls) - 1 in at:
            request = httpx.Request("POST", "https://openrouter.test/v1/chat/completions")
            raise cls("refused", response=httpx.Response(status, request=request), body=None)
        return scripted.chat.completions.create(**kwargs)

    kit.services.chat = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )
    return calls


def run(kit) -> list:
    return list(
        run_turn(
            [ChatMessage(role="user", content="Do you have a skateboard helmet?")],
            state=ConversationState(),
            photo=None,
            services=kit.services,
            settings=kit.settings,
        )
    )


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    sleeps: list[float] = []
    monkeypatch.setattr(metered, "_sleep", sleeps.append)
    return sleeps


@pytest.mark.parametrize("refused", [{0}, {1}, {0, 1}])
def test_a_429_at_any_step_is_retried_and_the_turn_answers(refused, no_waiting):
    kit = make_kit([SEARCH, ScriptedReply(content=ANSWER)])
    calls = refusing(kit, at=refused)
    events = run(kit)
    assert events[-1].type == "done" and not [e for e in events if e.type == "error"]
    assert len(calls) == 2 + len(refused)
    assert len(no_waiting) == len(refused)
    assert len(kit.ledger.entries) == 2  # the refused attempts are not spend
    assert events[-1].cost_usd == pytest.approx(sum(e.cost_usd for e in kit.ledger.entries))


def test_a_400_still_ends_the_turn_with_the_internal_error(no_waiting):
    kit = make_kit([SEARCH, ScriptedReply(content=ANSWER)])
    calls = refusing(kit, at={0}, status=400)
    events = run(kit)
    assert [e.type for e in events] == ["error"] and events[0].message == INTERNAL_ERROR
    assert len(calls) == 1 and no_waiting == [] and kit.ledger.entries == []


def test_three_refusals_in_a_row_end_the_turn_as_before(no_waiting):
    kit = make_kit([ScriptedReply(content=ANSWER)])
    calls = refusing(kit, at={0, 1, 2})
    events = run(kit)
    assert [e.type for e in events] == ["error"] and events[0].message == INTERNAL_ERROR
    assert len(calls) == 3 and kit.ledger.entries == []


def test_no_retry_when_the_turn_has_no_time_left(no_waiting):
    # a 1 s model_timeout_s leaves under MIN_RETRY_CALL_S for the retry, so the 429 ends the turn
    kit = make_kit([ScriptedReply(content=ANSWER)], settings=make_settings(model_timeout_s=1.0))
    calls = refusing(kit, at={0})
    events = run(kit)
    assert [e.type for e in events] == ["error"]
    assert len(calls) == 1 and no_waiting == []

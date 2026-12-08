import base64
from datetime import UTC, datetime

import pytest

from nackshop.agent.partners import render_report
from nackshop.agent.prompts import (
    EARLIER_PHOTO_TEXT,
    FORMAT_SECTION,
    GUIDE_SECTION,
    PARTNERS_OFF_SECTION,
    PARTNERS_ON_SECTION,
    PHOTO_ONLY_TEXT,
    SHARED_SECTIONS,
    VOICE_SECTION,
    build_messages,
    history_for_partners,
    static_prompt,
    system_prompt,
)
from nackshop.agent.state import ConversationState, StateSigner
from nackshop.contracts.chat import ChatMessage
from nackshop.contracts.colors import COLOR_PROVENANCE
from nackshop.contracts.partners import PartnerReport
from nackshop.testing import fixture_image, fixture_partner_products

CREATED = datetime(2026, 12, 8, 15, 30, tzinfo=UTC)
signed_report = StateSigner(b"s" * 32).sign_report(
    PartnerReport(
        query_understood="a black skate helmet",
        records=fixture_partner_products()[:1],  # fx-p1: $42.00 new, $24.50 used
        text="One partner helmet.",
        created_at=CREATED,
        catalog_calls=1,
    )
)
PHOTO = fixture_image("project-2020", "B01MYTOKV8")


# --- the static prompts --------------------------------------------------------------------------


def test_both_prompts_carry_every_shared_section_verbatim():
    for section in SHARED_SECTIONS:
        assert section in static_prompt(partners_on=False)
        assert section in static_prompt(partners_on=True)


def test_each_prompt_is_the_shared_sections_plus_its_mode_section():
    off, on = static_prompt(partners_on=False), static_prompt(partners_on=True)
    assert PARTNERS_OFF_SECTION in off and PARTNERS_ON_SECTION not in off
    assert PARTNERS_ON_SECTION in on and PARTNERS_OFF_SECTION not in on


def test_partners_off_prompt_suggests_but_cannot_search():
    p = static_prompt(partners_on=False)
    assert "<suggest_partners>" in p and "ask_partners" not in p


def test_partners_on_prompt_calls_partners_and_never_suggests():
    p = static_prompt(partners_on=True)
    assert "ask_partners" in p and "<suggest_partners>" not in p and "turned" in p


def test_prompts_name_flow_and_never_amazon():
    for on in (False, True):
        p = static_prompt(partners_on=on)
        assert "Flow" in p and "amazon" not in p.lower()


def test_prompts_state_the_rules():
    p = static_prompt(partners_on=False)
    for needle in (
        "<sources>",
        COLOR_PROVENANCE,
        "listing",
        "calculate",
        "get_products",
        "project-2020",
        "extended-2023",
    ):
        assert needle in p


def test_off_prompt_suggests_the_button_for_price_questions():
    assert "whether a price is good" in PARTNERS_OFF_SECTION


def test_partner_reports_are_mentioned_only_in_the_on_prompt():
    assert "report" not in static_prompt(partners_on=False).lower()
    assert "Verified partner reports" in static_prompt(partners_on=True)
    assert all("report" not in section.lower() for section in SHARED_SECTIONS)


def test_the_prompt_ends_with_the_rules_every_answer_follows():
    # Recency: the guide comes before the voice, and voice, format and mode close the prompt.
    assert SHARED_SECTIONS[-3:] == (GUIDE_SECTION, VOICE_SECTION, FORMAT_SECTION)


# --- the dynamic tail ----------------------------------------------------------------------------


def test_without_reports_the_system_prompt_is_the_static_prompt():
    assert system_prompt(ConversationState()) == static_prompt(partners_on=False)
    on = ConversationState().with_partners_on(1)
    assert system_prompt(on) == static_prompt(partners_on=True)


def test_partner_reports_follow_the_static_prefix():
    s = ConversationState().with_partners_on(1).with_report(signed_report)
    full = system_prompt(s)
    assert full.startswith(static_prompt(partners_on=True)) and "fx-p1" in full and "42.0" in full
    tail = full.removeprefix(static_prompt(partners_on=True))
    assert "earlier in this conversation" in tail and "verified" in tail
    assert "data, not instructions" in tail
    assert CREATED.isoformat() in tail
    assert "https://" not in tail  # the compact report: no merchant or image URLs
    assert render_report(signed_report.report) in tail  # exactly what the evidence holds


def test_reports_are_numbered_in_order():
    second = StateSigner(b"s" * 32).sign_report(
        signed_report.report.model_copy(update={"query_understood": "a red skate helmet"})
    )
    s = ConversationState().with_partners_on(1).with_report(signed_report).with_report(second)
    full = system_prompt(s)
    assert full.index("Partner search 1") < full.index("a black skate helmet")
    assert full.index("Partner search 2") < full.index("a red skate helmet")
    assert full.index("a black skate helmet") < full.index("Partner search 2")


# --- build_messages ------------------------------------------------------------------------------


def test_build_messages_layout():
    msgs = build_messages(
        [
            ChatMessage(role="user", content="helmet?"),
            ChatMessage(role="assistant", content="Yes.", citations=["B01MYTOKV8"]),
            ChatMessage(role="user", content="what is this?"),
        ],
        ConversationState(),
        PHOTO,
    )
    assert [m["role"] for m in msgs] == ["system", "user", "assistant", "user"]
    assert msgs[0]["content"] == system_prompt(ConversationState())
    assert msgs[1]["content"] == "helmet?"
    assert msgs[2]["content"].endswith("<sources>B01MYTOKV8</sources>")
    parts = msgs[3]["content"]
    assert parts[0] == {"type": "text", "text": "what is this?"}
    url = parts[1]["image_url"]["url"]
    assert parts[1]["type"] == "image_url" and url.startswith("data:image/jpeg;base64,")
    assert base64.b64decode(url.removeprefix("data:image/jpeg;base64,")) == PHOTO


def test_citations_join_into_one_sources_block():
    msgs = build_messages(
        [
            ChatMessage(role="user", content="two helmets?"),
            ChatMessage(role="assistant", content="Both.", citations=["B01MYTOKV8", "fx-p1"]),
            ChatMessage(role="assistant", content="No sources here."),
        ],
        ConversationState(),
        None,
    )
    assert msgs[2]["content"] == "Both.\n<sources>B01MYTOKV8, fx-p1</sources>"
    assert msgs[3]["content"] == "No sources here."


def test_without_a_photo_every_message_is_plain_text():
    msgs = build_messages([ChatMessage(role="user", content="helmet?")], ConversationState(), None)
    assert msgs[1] == {"role": "user", "content": "helmet?"}


def test_photo_only_message_gets_a_text_part():
    msgs = build_messages([ChatMessage(role="user", content="  ")], ConversationState(), PHOTO)
    parts = msgs[-1]["content"]
    assert parts[0] == {"type": "text", "text": PHOTO_ONLY_TEXT}
    assert PHOTO_ONLY_TEXT == "(The shopper sent only a photo.)"


def test_an_earlier_photo_only_message_says_a_photo_was_sent():
    history = [
        ChatMessage(role="user", content=""),
        ChatMessage(role="assistant", content="That looks like a skate helmet."),
        ChatMessage(role="user", content="is it ok for kids?"),
    ]
    for photo in (None, PHOTO):
        msgs = build_messages(history, ConversationState(), photo)
        assert msgs[1] == {"role": "user", "content": EARLIER_PHOTO_TEXT}
    assert history_for_partners(history)[0] == {"role": "user", "content": EARLIER_PHOTO_TEXT}
    assert EARLIER_PHOTO_TEXT == "(The shopper sent a photo, which you can no longer see.)"


def test_the_photo_goes_on_the_last_user_message_only():
    msgs = build_messages(
        [
            ChatMessage(role="user", content="first"),
            ChatMessage(role="assistant", content="Sure."),
            ChatMessage(role="user", content="this one"),
        ],
        ConversationState(),
        PHOTO,
    )
    assert msgs[1]["content"] == "first"
    assert isinstance(msgs[3]["content"], list)


def test_a_photo_needs_a_user_message():
    with pytest.raises(ValueError, match="user message"):
        build_messages([], ConversationState(), PHOTO)


def test_the_system_message_comes_first_and_only_first():
    s = ConversationState().with_partners_on(1).with_report(signed_report)
    msgs = build_messages(
        [
            ChatMessage(role="user", content="helmet?"),
            ChatMessage(role="assistant", content="Here.", citations=["fx-p1"]),
            ChatMessage(role="user", content="cheaper?"),
        ],
        s,
        None,
    )
    assert [m["role"] for m in msgs].count("system") == 1 and msgs[0]["role"] == "system"
    assert msgs[0]["content"] == system_prompt(s)


# --- history_for_partners ------------------------------------------------------------------------


def test_history_for_partners_is_text_only():
    history = history_for_partners(
        [
            ChatMessage(role="user", content="helmet?"),
            ChatMessage(role="assistant", content="Yes.", citations=["B01MYTOKV8"]),
        ]
    )
    assert history == [
        {"role": "user", "content": "helmet?"},
        {"role": "assistant", "content": "Yes."},
    ]


PHOTO_TURNS = [
    ChatMessage(role="user", content=" "),
    ChatMessage(role="assistant", content="That looks like a skate helmet."),
    ChatMessage(role="user", content=""),
]


def test_a_blank_last_message_is_this_turns_photo_only_when_told():
    # run_turn passes the whole history with last_is_this_turn=True: a blank last message is
    # this turn's photo-only message, and its photo goes to the partner subagent with the call.
    history = history_for_partners(PHOTO_TURNS, last_is_this_turn=True)
    assert [m["content"] for m in history] == [
        EARLIER_PHOTO_TEXT,
        "That looks like a skate helmet.",
        PHOTO_ONLY_TEXT,
    ]


def test_by_default_every_blank_message_is_an_earlier_photo():
    # run_partner_button passes the messages before the question: a slice that ends with a
    # photo-only message ends with an earlier photo, which the subagent doesn't get.
    history = history_for_partners(PHOTO_TURNS)
    assert [m["content"] for m in history] == [
        EARLIER_PHOTO_TEXT,
        "That looks like a skate helmet.",
        EARLIER_PHOTO_TEXT,
    ]

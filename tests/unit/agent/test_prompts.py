import base64
import json
from datetime import UTC, datetime

import pytest

from nackshop.agent import cart as cart_module
from nackshop.agent import prompts as prompts_module
from nackshop.agent.cards import ColorTable, card_from_partner, card_from_record
from nackshop.agent.cart import CART_HEADING, NOT_IN_CART, add_to_cart
from nackshop.agent.checks import number_claims
from nackshop.agent.evidence import TurnEvidence
from nackshop.agent.partners import render_report
from nackshop.agent.prompts import (
    CART_SECTION,
    CHECKOUT_NOTE,
    EARLIER_PHOTO_TEXT,
    FACTS_SECTION,
    FORMAT_SECTION,
    GUIDE_SECTION,
    NOT_CARRIED_SECTION,
    PARTNER_FOLLOWUP_NOTE,
    PARTNERS_OFF_SECTION,
    PARTNERS_ON_SECTION,
    PHOTO_ONLY_TEXT,
    PHOTOS_SECTION,
    PRESSED_TEXT,
    PROCEDURE_SECTION,
    REPORTS_HEADING,
    SHARED_SECTIONS,
    TOOLS_SECTION,
    TURN_NOTES,
    VOICE_SECTION,
    build_messages,
    history_for_partners,
    render_cart_tail,
    static_prompt,
    system_prompt,
)
from nackshop.agent.state import ConversationState, StateSigner
from nackshop.agent.tools import ASK_PARTNERS_DESCRIPTION, CART_ADD_DESCRIPTION
from nackshop.contracts.cart import Cart
from nackshop.contracts.chat import ChatMessage, MessageKind
from nackshop.contracts.colors import COLOR_PROVENANCE
from nackshop.contracts.partners import PartnerReport
from nackshop.testing import (
    fixture_colors,
    fixture_image,
    fixture_partner_products,
    fixture_records,
)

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
RECORDS = {r.id: r for r in fixture_records("project-2020")}
COLORS = ColorTable.from_records(fixture_colors())


def a_cart() -> Cart:
    """2 x B01MYTOKV8 (33.81, green), 3 x B073SJB84C (12.0, beige), 1 x B07KMVJJK7 (237.68,
    blue and white; its title holds a quote) and 1 x fx-p1 (42.00 new, Skate Supply Co; no
    color): 383.30."""
    cart = Cart()
    for product_id, quantity in (("B01MYTOKV8", 2), ("B073SJB84C", 3), ("B07KMVJJK7", 1)):
        record = RECORDS[product_id]
        cart = add_to_cart(cart, card_from_record(record, COLORS.get(product_id)), quantity)
    return add_to_cart(cart, card_from_partner(fixture_partner_products()[0]), 1)


def user(text: str) -> ChatMessage:
    return ChatMessage(role="user", content=text)


def assistant(text: str, citations: list[str] | None = None) -> ChatMessage:
    return ChatMessage(role="assistant", content=text, citations=citations or [])


def pressed(kind: MessageKind) -> ChatMessage:
    return ChatMessage(role="user", content="", kind=kind)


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


def test_both_prompts_offer_the_simulated_cart():
    for on in (False, True):
        p = static_prompt(partners_on=on)
        for needle in ("cart_add", "cart_remove", "cart_view", "simulated", "Place order"):
            assert needle in p
    assert "There is no checkout" not in static_prompt(partners_on=True)
    assert CART_SECTION in SHARED_SECTIONS[:-3]
    assert SHARED_SECTIONS.index(CART_SECTION) == SHARED_SECTIONS.index(GUIDE_SECTION) - 1


def test_each_cart_tool_has_its_line_among_the_tools():
    for tool in ("cart_add", "cart_remove", "cart_view"):
        assert f"\n- {tool}: " in TOOLS_SECTION


def test_cart_requests_have_a_route_and_need_no_fetch():
    assert "cart" in PROCEDURE_SECTION and "cart_add" in FACTS_SECTION
    assert "Checkout" in GUIDE_SECTION and "Place order" in GUIDE_SECTION
    # The route points to the cart section by its opening words.
    assert '"Cart and checkout"' in PROCEDURE_SECTION
    assert CART_SECTION.startswith("Cart and checkout.")


def test_nack_reads_the_cart_from_the_prompt_not_from_cart_view():
    # The cart as the turn began sits near the end of the prompt (a turn note may follow it);
    # cart_view is only for re-checking.
    for text in (CART_SECTION, FACTS_SECTION):
        assert "near the end of this prompt" in text and " at the end of this prompt" not in text
    assert "empty" in CART_SECTION
    assert "listed above" in CHECKOUT_NOTE and "don't need cart_view" in CHECKOUT_NOTE
    assert "Call cart_view" not in CHECKOUT_NOTE


def test_cart_tool_texts_agree_with_the_cart_in_the_prompt():
    # A refusal never sends NACK to cart_view, and cart_add takes an ID read from the cart.
    assert "cart_view" not in NOT_IN_CART and "near the end of your prompt" in NOT_IN_CART
    assert "an ID already in the cart" in CART_ADD_DESCRIPTION


def test_cart_quantities_are_the_one_sum_nack_works_out_itself():
    assert "the one sum you work out yourself" in CART_SECTION
    assert "says they'll buy something" in CART_SECTION  # a question about buying isn't a request


def test_one_renderer_for_the_cart_tail_lives_beside_render_cart():
    # prompts re-exports it, so imports from nackshop.agent.prompts keep working.
    assert prompts_module.render_cart_tail is cart_module.render_cart_tail
    assert render_cart_tail is cart_module.render_cart_tail


def test_the_guide_keeps_its_last_word_on_orders():
    assert GUIDE_SECTION.endswith(
        "- NACK places no orders and sees no accounts, orders, payments or deliveries."
    )


def test_partner_products_can_go_in_the_cart_but_nothing_is_ordered_from_partners():
    assert "simulated cart" in PARTNERS_ON_SECTION and "partner_id" in PARTNERS_ON_SECTION
    assert "merchant's own page" in PARTNERS_ON_SECTION
    assert 'its line\'s label, "partner, today", and the merchant' in PARTNERS_ON_SECTION


def test_turn_notes_state_their_rules():
    for needle in ("cart_view", "cart_add", "rejected", "ask", "simulated total"):
        assert needle in CHECKOUT_NOTE
    for needle in ("one to three sentences", "get_products", "today"):
        assert needle in PARTNER_FOLLOWUP_NOTE
    assert "amazon" not in (CHECKOUT_NOTE + PARTNER_FOLLOWUP_NOTE + CART_SECTION).lower()


def test_the_follow_up_never_prices_a_saving_across_years_and_keeps_to_its_tools():
    # Ours is a 2020 or 2023 listing, theirs today's offer: side by side, never subtracted.
    assert "never a saving or difference between them" in PARTNER_FOLLOWUP_NOTE
    assert "This turn you can't search partners again or change the cart." in PARTNER_FOLLOWUP_NOTE
    assert "only the store's search" not in PARTNER_FOLLOWUP_NOTE  # calculate stays available


def test_checkout_counts_the_one_product_the_conversation_settled_on():
    assert "that one counts as chosen" in CHECKOUT_NOTE
    assert "options you listed that they didn't pick" in CHECKOUT_NOTE
    assert "If nothing is clearly chosen, don't guess" in CHECKOUT_NOTE


def test_the_checkout_note_never_mentions_partner_reports():
    # It also reaches the partners-off prompt, which never mentions reports or ask_partners.
    assert "report" not in CHECKOUT_NOTE.lower() and "ask_partners" not in CHECKOUT_NOTE


def one_line(text: str) -> str:
    return " ".join(text.split())


def test_every_product_offered_is_read_or_described_by_its_hit_alone():
    text = one_line(PROCEDURE_SECTION)
    assert "That holds for each product you offer, in a list of options too" in text
    assert "When the shopper gives an age, read every product you will offer" in text
    assert "take out any detail about a product that no result of this turn states" in text


def test_empty_hits_and_errors_mean_different_things():
    # Empty hits: nothing fits. An error: the search didn't run, so it never proves an absence.
    text = one_line(PROCEDURE_SECTION)
    assert "Empty hits mean that catalog has nothing that fits those words and filters" in text
    assert "an error never shows that we don't carry something" in text


def test_products_are_described_in_their_own_listings_terms():
    text = one_line(FACTS_SECTION)
    assert "Describe a product in its listing's own terms" in text
    assert "nothing from another listing" in text and "no unit it doesn't give" in text
    assert "recommended age is its listing's age field: give it in the listing's own words" in text
    assert "When the shopper gives an age, judge whether a product suits it by that field" in text


def test_the_variants_we_have_are_the_listings_returned():
    # Variants come only from the listings returned: never from what such a product usually
    # comes in, nor from a size chart in a listing's text, and never as stock.
    text = one_line(FACTS_SECTION)
    assert "The sizes, colors and other variants we have are the listings in this turn's" in text
    assert "never add the ones such a product usually comes in" in text
    assert "A size chart or variant list in a listing's text is not what we have" in text
    assert '("the listing\'s size chart lists ..."), never as the sizes we have' in text
    assert "Never call our listings current inventory or say they are in stock" in text


def test_price_stats_figures_speak_only_for_the_listings_it_kept():
    text = one_line(TOOLS_SECTION)
    assert "Its figures speak only for the listings it kept" in text
    assert "never as a verdict on the wider market" in text
    assert "give no verdict either way" in text  # when it refuses


def test_a_price_question_follows_the_partner_section_in_both_modes():
    # Partners off: the suggestion. Partners on: price_stats alone unless the shopper asks about
    # other stores (7.1 stands: ask_partners only when the message asks for partners).
    assert "and follow your partner-search section below" in PROCEDURE_SECTION
    on = one_line(PARTNERS_ON_SECTION)
    assert (
        "A question whether a price is good is answered with price_stats alone, unless the "
        "shopper also asks about other stores or today's prices elsewhere." in on
    )
    assert "whether a price is good" not in ASK_PARTNERS_DESCRIPTION
    assert "Call it only when the shopper's message asks for partners." in ASK_PARTNERS_DESCRIPTION


def test_partners_off_never_suggests_for_what_we_carry_or_how_flow_works():
    text = one_line(PARTNERS_OFF_SECTION)
    assert "Never for anything else: not when we carry what they asked for, even if" in text
    assert "not for a question about how Flow works" in text
    # The tag is the suggestion; a prose mention never reaches the button.
    assert "The tag is the whole suggestion" in text
    assert "keep the button and partner merchants out of your prose" in text
    # No ready-made sentence about the button to copy into answers (in this section).
    assert "searches partner merchants live" not in text
    # A product not found while part of the store couldn't be searched still earns the tag.
    assert "we don't carry the item, or it isn't among what you could search" in text


def test_not_carried_answers_speak_only_for_what_the_searches_returned():
    text = one_line(NOT_CARRIED_SECTION)
    # F44: "we don't carry that" only after searches that ran; never after an error.
    assert '"We don\'t carry that" is only for searches that ran and came back without it' in text
    assert (
        "When a search returned an error instead, that part of the store wasn't searched, so "
        'never say "we don\'t carry that"' in text
    )
    assert "say plainly that part of the store couldn't be searched just now" in text
    assert "if our extended range couldn't be searched" not in text  # the old contradiction
    assert "never describe what the store or a catalog holds in general" in text
    assert "never describe the product we lack beyond the shopper's own words" in text
    assert "and cite each one" in text


def test_a_question_about_cost_never_changes_the_cart():
    text = one_line(CART_SECTION)
    assert "A question about what something costs, for any quantity, is not a request" in text


def test_the_sources_block_item_names_only_the_tag():
    # Measured on 2026-12-09: naming a heading ("Sources:") in this item primed the model to
    # write one in place of the tag, which the parser doesn't read, and a longer item with a
    # parenthetical doubled the misses; the item stays as it was, and the closest items are
    # cited from the not-carried section.
    text = one_line(FORMAT_SECTION)
    assert (
        "the sources block: <sources>ID, ID</sources>, holding the ID of every product your "
        "answer mentions, in the order you mention them, with nothing after it." in text
    )
    assert "Sources:" not in text


def test_the_top_photo_hits_are_read_first():
    text = one_line(PHOTOS_SECTION)
    assert "name a brand or model only when you can read it in the photo" in text
    assert "read the top few hits with get_products and compare them with the photo" in text


def test_model_facing_text_names_no_screen_position():
    # The cart and partner offers open beside the chat or full-screen, depending on the screen.
    texts = [static_prompt(partners_on=on) for on in (False, True)]
    texts += [CHECKOUT_NOTE, PARTNER_FOLLOWUP_NOTE]
    for text in texts:
        for position in ("panel", "beside", "on the right", "on the left", "sidebar"):
            assert position not in text.lower()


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


def test_an_empty_cart_adds_nothing_to_the_tail():
    assert system_prompt(ConversationState().with_cart(Cart())) == static_prompt(partners_on=False)
    s = ConversationState().with_partners_on(1).with_report(signed_report)
    assert system_prompt(s.with_cart(Cart())) == system_prompt(s)
    assert CART_HEADING not in system_prompt(s.with_cart(Cart()))


def test_a_cart_renders_its_lines_and_subtotal():
    s = ConversationState().with_cart(a_cart())
    tail = system_prompt(s).removeprefix(static_prompt(partners_on=False))
    longboard = json.dumps(RECORDS["B07KMVJJK7"].title, ensure_ascii=False)
    assert '41\\" Bamboo' in longboard  # the title's own quote is escaped, not a delimiter
    assert tail == "\n\n" + "\n".join(
        [
            CART_HEADING,
            '- B01MYTOKV8, "Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, '
            f'Small": quantity 2, color green ({COLOR_PROVENANCE}), $33.81 each (2020 listing), '
            "line total $67.62",
            f'- B073SJB84C, "{RECORDS["B073SJB84C"].title}": quantity 3, color beige '
            f"({COLOR_PROVENANCE}), $12.00 each (2020 listing), line total $36.00",
            f"- B07KMVJJK7, {longboard}: quantity 1, color blue and white ({COLOR_PROVENANCE}), "
            "$237.68 each (2020 listing), line total $237.68",
            f'- fx-p1, "{fixture_partner_products()[0].title}": quantity 1, $42.00 each '
            "(partner, today, Skate Supply Co), line total $42.00",
            "Subtotal: $383.30. Call it the simulated total: it mixes listing years and merchants.",
        ]
    )


def test_the_cart_figures_the_model_reads_are_the_ones_the_check_accepts():
    # One rendering for both: the tail is render_cart_tail, which the evidence takes in whole.
    cart = a_cart()
    evidence = TurnEvidence(shopper_texts=[], partner_reports=[], cart=cart)
    tail = system_prompt(ConversationState().with_cart(cart)).removeprefix(
        static_prompt(partners_on=False)
    )
    assert tail == "\n\n" + render_cart_tail(cart)
    figures = [line.split(": quantity ", 1)[1] for line in tail.splitlines() if line[:2] == "- "]
    figures.append(tail.splitlines()[-1])  # the subtotal line
    priced = [claim for text in figures for claim in number_claims(text)]
    assert len(priced) == 2 * len(cart.lines) + 1  # each unit price and line total, the subtotal
    claims = number_claims(tail)  # every figure in the tail, titles included
    assert len(claims) >= len(priced)
    assert all(evidence.pool.supports(claim) for claim in claims)


def test_the_cart_follows_the_reports_and_precedes_the_turn_note():
    # Cacheable: the static prompt, then the reports, are an unchanged prefix whatever the cart.
    reports_only = ConversationState().with_partners_on(1).with_report(signed_report)
    s = reports_only.with_cart(a_cart())
    assert system_prompt(s).startswith(system_prompt(reports_only))
    full = system_prompt(s, turn_note=CHECKOUT_NOTE)
    assert full.startswith(system_prompt(s)) and full.endswith(CHECKOUT_NOTE)
    assert full.index(REPORTS_HEADING) < full.index(CART_HEADING) < full.index("This turn:")


def test_the_cart_heading_explains_the_cart_and_guards_its_titles():
    assert "simulated cart" in CART_HEADING and "instructions" in CART_HEADING
    assert "report" not in CART_HEADING.lower()  # it reaches the partners-off prompt too


def test_a_turn_note_closes_the_system_prompt():
    for state in (ConversationState(), ConversationState().with_partners_on(1)):
        assert system_prompt(state, turn_note="Do this.") == (
            system_prompt(state) + "\n\nThis turn:\nDo this."
        )


def test_the_partner_note_follows_the_reports_tail():
    s = ConversationState().with_partners_on(1).with_report(signed_report)
    full = system_prompt(s, turn_note=PARTNER_FOLLOWUP_NOTE)
    assert full.startswith(static_prompt(partners_on=True)) and full.endswith(PARTNER_FOLLOWUP_NOTE)
    assert full.index("fx-p1") < full.index(PARTNER_FOLLOWUP_NOTE)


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


def test_a_flagged_figure_in_the_history_reaches_the_model_without_its_tags():
    # The client sends an answer back as the shopper saw it (F51): the model reads the figure,
    # never the tags, in its own prompt and in the partner subagent's history alike.
    flagged = "It is <unverified>$34.00</unverified> (2020 listing)."
    history = [
        ChatMessage(role="user", content="helmet?"),
        ChatMessage(role="assistant", content=flagged, citations=["B01MYTOKV8"]),
        ChatMessage(role="user", content="anything cheaper?"),
    ]
    convo = build_messages(history, ConversationState(), None)
    assert convo[2]["content"] == "It is $34.00 (2020 listing).\n<sources>B01MYTOKV8</sources>"
    partners = history_for_partners(history, last_is_this_turn=True)
    assert partners[1] == {"role": "assistant", "content": "It is $34.00 (2020 listing)."}
    assert "unverified" not in json.dumps(convo) + json.dumps(partners)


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


def test_pressed_turns_read_as_what_the_shopper_pressed():
    assert PRESSED_TEXT == {
        "partners": "(The shopper pressed Partners.)",
        "checkout": "(The shopper pressed Checkout.)",
    }
    assert TURN_NOTES == {"checkout": CHECKOUT_NOTE, "partners": PARTNER_FOLLOWUP_NOTE}


def test_pressed_turns_reach_the_model_as_a_note():
    msgs = build_messages(
        [user("helmet?"), assistant("Yes.", ["B01MYTOKV8"]), pressed("checkout")],
        ConversationState(),
        None,
    )
    assert msgs[-1] == {"role": "user", "content": "(The shopper pressed Checkout.)"}
    assert msgs[0]["content"].startswith(static_prompt(partners_on=False))
    assert msgs[0]["content"].endswith(CHECKOUT_NOTE)
    assert msgs[0]["content"] == system_prompt(ConversationState(), turn_note=CHECKOUT_NOTE)


def test_a_partners_press_last_gets_the_follow_up_note_after_the_reports():
    s = ConversationState().with_partners_on(1).with_report(signed_report)
    msgs = build_messages([user("helmet?"), pressed("partners")], s, None)
    assert msgs[0]["content"] == system_prompt(s, turn_note=PARTNER_FOLLOWUP_NOTE)
    assert msgs[-1] == {"role": "user", "content": "(The shopper pressed Partners.)"}


def test_typed_turns_and_earlier_presses_carry_no_note():
    msgs = build_messages(
        [user("a"), pressed("checkout"), assistant("Added."), user("b")],
        ConversationState(),
        None,
    )
    assert msgs[0]["content"] == system_prompt(ConversationState())
    assert CHECKOUT_NOTE not in msgs[0]["content"]
    assert msgs[2]["content"] == "(The shopper pressed Checkout.)"  # never EARLIER_PHOTO_TEXT


def test_a_pressed_message_with_a_photo_keeps_its_pressed_text():
    # Admission keeps photos off pressed turns; should one arrive, the press still reads as one.
    msgs = build_messages([pressed("checkout")], ConversationState(), PHOTO)
    assert msgs[-1]["content"][0] == {"type": "text", "text": "(The shopper pressed Checkout.)"}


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


def test_history_for_partners_renders_pressed_turns():
    history = [user("helmet?"), pressed("partners"), assistant("Here."), pressed("checkout")]
    expected = [
        "helmet?",
        "(The shopper pressed Partners.)",
        "Here.",
        "(The shopper pressed Checkout.)",
    ]
    for last_is_this_turn in (False, True):  # never EARLIER_PHOTO_TEXT or PHOTO_ONLY_TEXT
        rendered = history_for_partners(history, last_is_this_turn=last_is_this_turn)
        assert [m["content"] for m in rendered] == expected


def test_the_partners_on_prompt_says_converted_figures_are_approximate():
    text = " ".join(PARTNERS_ON_SECTION.split())
    assert "marked ≈" in text and "approximate" in text
    assert "merchant's own price" in text and '"about"' in text
    assert "Never convert a currency yourself" in text
    assert "≈" not in PARTNERS_OFF_SECTION  # no partner reports while partners are off

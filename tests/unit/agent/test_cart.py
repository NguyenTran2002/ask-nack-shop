"""The cart, in code (checkout backend plan, Task 3; simulated, decision F31): one price per line
from a record or a signed partner report, quantities that add up within the limits, removal, the
product lookup behind `cart_add`, and the cart as the model reads it."""

import re
from datetime import UTC, datetime

import pytest

from nackshop.agent.cards import ColorTable, card_from_partner, card_from_record
from nackshop.agent.cart import (
    CART_AFTER_PARTNERS,
    CART_FULL,
    CART_NOTE,
    LINE_FULL,
    NO_NEW_USD_OFFER,
    NO_PRICE,
    NOT_IN_CART,
    PRICE_RANGE,
    STATE_FULL,
    UNKNOWN_PRODUCT,
    CartRefusal,
    add_to_cart,
    line_for,
    remove_from_cart,
    render_cart,
    resolve_card,
)
from nackshop.agent.checks import number_claims
from nackshop.agent.state import ConversationState, StateSigner
from nackshop.contracts.cart import CART_LABELS, MAX_CART_LINES, MAX_LINE_QUANTITY, Cart
from nackshop.contracts.partners import PartnerOffer, PartnerProduct, PartnerReport
from nackshop.testing.fixtures import fixture_colors, fixture_records
from nackshop.testing.partners import fixture_partner_products
from nackshop.testing.services import fixture_retriever

RECORDS = {r.id: r for r in fixture_records("project-2020") + fixture_records("extended-2023")}
COLORS = ColorTable.from_records(fixture_colors())
SIGNER = StateSigner(b"s" * 32)


def card(product_id: str):
    """A catalog product's card, as `get_products` builds it."""
    return card_from_record(RECORDS[product_id], COLORS.get(product_id))


def partner(partner_id: str) -> PartnerProduct:
    return next(p for p in fixture_partner_products() if p.partner_id == partner_id)


def used_only_partner() -> PartnerProduct:
    offer = PartnerOffer(
        merchant="Board Swap", price=21.0, condition="used", url="https://board.example/p/1"
    )
    return PartnerProduct(
        partner_id="fx-used", title="Used helmet", image_url=None, offers=[offer], source="shopify"
    )


def report(*products: PartnerProduct) -> PartnerReport:
    return PartnerReport(
        query_understood="helmet",
        records=list(products),
        text="Partner helmets.",
        created_at=datetime(2026, 12, 8, tzinfo=UTC),
        catalog_calls=1,
    )


def state_with(*reports: PartnerReport) -> ConversationState:
    state = ConversationState().with_partners_on(1)
    for each in reports:
        state = state.with_report(SIGNER.sign_report(each))
    return state


class SpyRetriever:
    """The fixture retriever, recording each `get_products` call."""

    def __init__(self) -> None:
        self._inner = fixture_retriever()
        self.calls: list[list[str]] = []

    def get_products(self, ids: list[str]):
        self.calls.append(list(ids))
        return self._inner.get_products(ids)


def single_priced_ids() -> list[str]:
    return [
        r.id
        for r in fixture_records("project-2020")
        if r.price is not None and r.price.low == r.price.high
    ]


# --- one line, one price -----------------------------------------------------------------------


def test_lines_take_one_price_and_the_right_label():
    helmet = line_for(card("B01MYTOKV8"), 1)
    assert (helmet.unit_price, helmet.label, helmet.quantity) == (33.81, "2020 listing", 1)
    assert helmet.card == card("B01MYTOKV8")
    assert line_for(card("B09X9XW42H"), 1).label == "2023 listing"
    p1 = line_for(card_from_partner(partner("fx-p1")), 1)
    assert (p1.unit_price, p1.label) == (42.0, "partner, today")
    assert p1.card.merchant == "Skate Supply Co"
    assert line_for(card_from_partner(partner("fx-p7")), 3).unit_price == 59.99  # not refurbished


@pytest.mark.parametrize(
    ("subject", "reason"),
    [
        (card("B07944PNH6"), PRICE_RANGE),
        (card("B07SPV6B1F"), NO_PRICE),
        (card_from_partner(used_only_partner()), NO_NEW_USD_OFFER),
    ],
)
def test_lines_without_one_price_are_refused(subject, reason):
    with pytest.raises(CartRefusal, match=re.escape(reason)):
        line_for(subject, 1)


def test_refusals_and_the_note_hold_no_checked_figures():
    # A figure in an error result is not evidence: a message the model passes on must hold none.
    messages = [
        UNKNOWN_PRODUCT,
        NO_PRICE,
        PRICE_RANGE,
        NO_NEW_USD_OFFER,
        LINE_FULL,
        CART_FULL,
        NOT_IN_CART,
        STATE_FULL,
        CART_AFTER_PARTNERS,
        CART_NOTE,
    ]
    for message in messages:
        assert number_claims(message) == [], message
    assert str(MAX_LINE_QUANTITY) in LINE_FULL and str(MAX_CART_LINES) in CART_FULL


def test_the_note_speaks_like_a_store_and_names_no_screen_position():
    # The cart opens as a side panel or full-screen, depending on the screen: never say where.
    assert not any(word in CART_NOTE.lower() for word in ("beside", "panel", "right", "left"))
    # A store's cart: the total, no listing years or source labels, no hedging (Dec 9).
    assert "call it the total" in CART_NOTE and "merchant" in CART_NOTE
    assert not any(f'"{label}"' in CART_NOTE for label in CART_LABELS.values())
    for word in ("simulated", "listing", "2020", "2023", "today", "payment", "charged"):
        assert word not in CART_NOTE.lower(), word
    assert "Place order" in CART_NOTE


# --- adding and removing -----------------------------------------------------------------------


def test_add_merges_quantities_and_refuses_past_ten():
    cart = add_to_cart(add_to_cart(Cart(), card("B01MYTOKV8"), 4), card("B01MYTOKV8"), 6)
    assert len(cart.lines) == 1 and cart.lines[0].quantity == 10 and cart.subtotal == 338.1
    with pytest.raises(CartRefusal, match="10"):
        add_to_cart(cart, card("B01MYTOKV8"), 1)
    assert cart.lines[0].quantity == 10  # unchanged


def test_add_appends_new_products_in_order_and_keeps_a_merged_lines_place():
    cart = add_to_cart(Cart(), card("B01MYTOKV8"), 1)
    cart = add_to_cart(cart, card("B00M553N6G"), 1)
    cart = add_to_cart(cart, card("B01MYTOKV8"), 2)
    assert [(line.card.product_id, line.quantity) for line in cart.lines] == [
        ("B01MYTOKV8", 3),
        ("B00M553N6G", 1),
    ]
    assert cart.subtotal == 139.56  # 3 x 33.81 + 38.13


def test_more_of_a_partner_product_takes_its_latest_price():
    cheaper = partner("fx-p1").model_copy(deep=True)
    cheaper.offers[0].price = 40.0
    cart = add_to_cart(Cart(), card_from_partner(partner("fx-p1")), 1)
    cart = add_to_cart(cart, card_from_partner(cheaper), 1)
    [line] = cart.lines
    assert (line.quantity, line.unit_price, cart.subtotal) == (2, 40.0, 80.0)


def test_a_refused_add_leaves_the_cart_alone():
    cart = add_to_cart(Cart(), card("B01MYTOKV8"), 1)
    with pytest.raises(CartRefusal, match=re.escape(PRICE_RANGE)):
        add_to_cart(cart, card("B07944PNH6"), 1)
    assert [line.card.product_id for line in cart.lines] == ["B01MYTOKV8"]


def test_a_21st_product_is_refused():
    ids = single_priced_ids()
    assert len(ids) > MAX_CART_LINES
    cart = Cart()
    for product_id in ids[:MAX_CART_LINES]:
        cart = add_to_cart(cart, card(product_id), 1)
    assert len(cart.lines) == MAX_CART_LINES
    with pytest.raises(CartRefusal, match=re.escape(CART_FULL)):
        add_to_cart(cart, card(ids[MAX_CART_LINES]), 1)
    # More of a product already there is not a new line.
    assert add_to_cart(cart, card(ids[0]), 1).lines[0].quantity == 2


def test_remove_drops_or_decrements_and_refuses_strangers():
    cart = add_to_cart(add_to_cart(Cart(), card("B01MYTOKV8"), 3), card("B00M553N6G"), 1)
    one_less = remove_from_cart(cart, "B01MYTOKV8", 1)
    assert [(line.card.product_id, line.quantity) for line in one_less.lines] == [
        ("B01MYTOKV8", 2),
        ("B00M553N6G", 1),
    ]
    assert one_less.subtotal == 105.75  # 2 x 33.81 + 38.13
    gone = remove_from_cart(cart, "B01MYTOKV8", None)
    assert [line.card.product_id for line in gone.lines] == ["B00M553N6G"]
    assert gone.subtotal == 38.13
    assert remove_from_cart(cart, "B01MYTOKV8", 3) == gone  # all of them
    assert remove_from_cart(cart, "B01MYTOKV8", 10) == gone  # more than there are
    assert remove_from_cart(gone, "B00M553N6G", None) == Cart()
    with pytest.raises(CartRefusal, match=re.escape(NOT_IN_CART)):
        remove_from_cart(cart, "B07944PNH6", None)
    with pytest.raises(CartRefusal, match=re.escape(NOT_IN_CART)):
        remove_from_cart(Cart(), "B01MYTOKV8", 1)


# --- finding the product -----------------------------------------------------------------------


def test_resolve_card_reads_reports_then_catalogs():
    retriever = SpyRetriever()
    state = state_with(report(partner("fx-p1"), partner("fx-p2")))
    p1 = resolve_card("fx-p1", state=state, retriever=retriever, colors=COLORS)
    assert p1 == card_from_partner(partner("fx-p1")) and retriever.calls == []
    helmet = resolve_card("B01MYTOKV8", state=state, retriever=retriever, colors=COLORS)
    assert helmet == card("B01MYTOKV8") and helmet.source == "project-2020"
    assert helmet.color_primary == COLORS.get("B01MYTOKV8").color_primary
    assert retriever.calls == [["B01MYTOKV8"]]
    mothman = resolve_card("B09X9XW42H", state=state, retriever=retriever, colors=None)
    assert mothman.source == "extended-2023" and mothman.color_primary is None
    for unknown in ("B000000000", "nope", "fx-p9", "b01mytokv8", "B01MYTOKV8\n"):
        with pytest.raises(CartRefusal, match=re.escape(UNKNOWN_PRODUCT)):
            resolve_card(unknown, state=state, retriever=retriever, colors=COLORS)
    # Only an ID shaped like a catalog ID is looked up.
    assert retriever.calls == [["B01MYTOKV8"], ["B09X9XW42H"], ["B000000000"]]


def test_resolve_card_uses_the_latest_report():
    cheaper = partner("fx-p1").model_copy(deep=True)
    cheaper.offers[0].price = 40.0
    state = state_with(report(partner("fx-p1")), report(cheaper), report(partner("fx-p2")))
    found = resolve_card("fx-p1", state=state, retriever=SpyRetriever(), colors=COLORS)
    assert found.price_low == 40.0


def test_a_partner_product_without_a_new_usd_offer_resolves_then_refuses_its_line():
    state = state_with(report(used_only_partner()))
    found = resolve_card("fx-used", state=state, retriever=SpyRetriever(), colors=COLORS)
    with pytest.raises(CartRefusal, match=re.escape(NO_NEW_USD_OFFER)):
        add_to_cart(Cart(), found, 1)


# --- what the model reads ----------------------------------------------------------------------


def test_render_cart_has_line_totals_subtotal_and_note():
    cart = add_to_cart(Cart(), card("B01MYTOKV8"), 2)
    cart = add_to_cart(cart, card_from_partner(partner("fx-p1")), 1)
    cart = add_to_cart(cart, card("B00061HJ66"), 3)  # 3 x 8.70: 26.1 in decimal, not 26.0999...
    body = render_cart(cart)
    assert body == {
        "lines": [
            {
                "product_id": "B01MYTOKV8",
                "title": RECORDS["B01MYTOKV8"].title,
                "quantity": 2,
                "unit_price": 33.81,
                "line_total": 67.62,
                "merchant": None,
            },
            {
                "product_id": "fx-p1",
                "title": partner("fx-p1").title,
                "quantity": 1,
                "unit_price": 42.0,
                "line_total": 42.0,
                "merchant": "Skate Supply Co",
            },
            {
                "product_id": "B00061HJ66",
                "title": RECORDS["B00061HJ66"].title,
                "quantity": 3,
                "unit_price": 8.7,
                "line_total": 26.1,
                "merchant": None,
            },
        ],
        "subtotal": 135.72,
        "note": CART_NOTE,
    }
    assert render_cart(Cart()) == {"lines": [], "subtotal": 0.0, "note": CART_NOTE}
    # The line's label (its listing year) stays on the line, never in what the model reads.
    assert cart.lines[0].label == "2020 listing" and "listing" not in str(body["lines"])

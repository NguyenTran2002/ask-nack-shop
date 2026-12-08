"""The cart tools in the runtime (checkout backend plan, Task 3): `cart_add` prices a product from
its record or a signed partner report, never from the model; parallel cart calls in one step
compose in call order; refusals come back with a reason to pass on; cart calls wait for a
same-step partner search; and the cart never grows the signed state past its limit."""

import itertools
import json
import threading
import time
from datetime import UTC, datetime

import pytest

from nackshop.agent.cart import (
    CART_AFTER_PARTNERS,
    CART_NOTE,
    LINE_FULL,
    NO_NEW_USD_OFFER,
    NO_PRICE,
    NOT_IN_CART,
    PRICE_RANGE,
    STATE_FULL,
    UNKNOWN_PRODUCT,
    add_to_cart,
    resolve_card,
)
from nackshop.agent.evidence import TurnEvidence
from nackshop.agent.state import ConversationState
from nackshop.agent.tools import (
    CART_ADD_DESCRIPTION,
    CART_REMOVE_DESCRIPTION,
    CART_VIEW_DESCRIPTION,
    ToolCall,
    TurnContext,
    run_tool_calls,
    step_label,
    tool_specs,
)
from nackshop.contracts.cart import Cart
from nackshop.contracts.partners import PartnerOffer, PartnerProduct, PartnerReport
from nackshop.testing.fixtures import fixture_colors, fixture_records
from nackshop.testing.partners import fixture_partner_products
from nackshop.testing.services import fake_partner_search, make_kit, make_settings

_ids = itertools.count()
TITLES = {r.id: r.title for r in fixture_records("project-2020") + fixture_records("extended-2023")}
COLORS = {c.product_id: c for c in fixture_colors()}


def ctx(kit, photo=None, state=None) -> TurnContext:
    return TurnContext(
        kit.services,
        kit.settings,
        kit.services.turn_client(kit.settings, "trace-1"),
        photo,
        history=[{"role": "user", "content": "earlier question"}],
        state=state or ConversationState(),
    )


def call(name: str, **args) -> ToolCall:
    return ToolCall(f"call-{next(_ids)}", name, json.dumps(args))


def evidence() -> TurnEvidence:
    return TurnEvidence(shopper_texts=[], partner_reports=[])


def error_of(out) -> str:
    return json.loads(out.content)["error"]


def used_only_partner() -> PartnerProduct:
    offer = PartnerOffer(
        merchant="Board Swap", price=21.0, condition="used", url="https://board.example/p/1"
    )
    return PartnerProduct(
        partner_id="fx-used", title="Used helmet", image_url=None, offers=[offer], source="shopify"
    )


def with_report(kit, products) -> ConversationState:
    report = PartnerReport(
        query_understood="helmet",
        records=list(products),
        text="Partner helmets.",
        created_at=datetime(2026, 12, 8, tzinfo=UTC),
        catalog_calls=1,
    )
    signed = kit.services.signer.sign_report(report)
    return ConversationState().with_partners_on(1).with_report(signed)


def holding(kit, *items: tuple[str, int]) -> ConversationState:
    """A state whose cart holds `items` (product ID, quantity), priced as cart_add prices them."""
    cart = Cart()
    for product_id, quantity in items:
        found = resolve_card(
            product_id,
            state=ConversationState(),
            retriever=kit.services.retriever,
            colors=kit.services.colors,
        )
        cart = add_to_cart(cart, found, quantity)
    return ConversationState().with_cart(cart)


def spy_on_get_products(kit, monkeypatch) -> list[list[str]]:
    calls: list[list[str]] = []
    real = kit.services.retriever.get_products

    def spy(ids):
        calls.append(list(ids))
        return real(ids)

    monkeypatch.setattr(kit.services.retriever, "get_products", spy)
    return calls


# --- cart_add ----------------------------------------------------------------------------------


def test_cart_add_prices_from_the_record_and_returns_the_cart():
    kit = make_kit()
    [out] = run_tool_calls([call("cart_add", product_id="B01MYTOKV8")], ctx(kit), evidence(), 0)
    assert not out.is_error and out.refused is None
    body = json.loads(out.content)
    title = TITLES["B01MYTOKV8"]
    assert body["added"] == {"product_id": "B01MYTOKV8", "title": title, "quantity": 1}
    assert body["cart"] == {
        "lines": [
            {
                "product_id": "B01MYTOKV8",
                "title": title,
                "quantity": 1,
                "unit_price": 33.81,
                "line_total": 33.81,
                "label": "2020 listing",
                "merchant": None,
            }
        ],
        "subtotal": 33.81,
        "note": CART_NOTE,
    }
    assert body["cart"]["subtotal"] == 33.81 and out.cart.lines[0].label == "2020 listing"
    assert out.citable == {"B01MYTOKV8": "project-2020"} and set(out.cards) == {"B01MYTOKV8"}
    assert out.cards["B01MYTOKV8"].color_primary == COLORS["B01MYTOKV8"].color_primary
    assert out.product_ids == ["B01MYTOKV8"] and out.searched == []
    assert out.summary == f'Added "{title[:59]}…"; cart total $33.81'
    assert out.partner_report is None and "http" not in out.content


def test_cart_add_works_for_a_product_from_an_earlier_turn(monkeypatch):
    kit = make_kit()
    looked_up = spy_on_get_products(kit, monkeypatch)
    # No search this turn and nothing in the evidence: the record is read underneath.
    [out] = run_tool_calls(
        [call("cart_add", product_id="B01MYTOKV8", quantity=2)], ctx(kit), evidence(), 0
    )
    assert not out.is_error and looked_up == [["B01MYTOKV8"]]
    assert out.cart.lines[0].unit_price == 33.81 and out.cart.subtotal == 67.62
    assert json.loads(out.content)["added"]["quantity"] == 2


def test_parallel_cart_calls_in_one_step_compose():
    kit = make_kit()
    outs = run_tool_calls(
        [
            call("cart_add", product_id="B01MYTOKV8"),
            call("cart_add", product_id="B00M553N6G"),
            call("cart_add", product_id="B07944PNH6"),  # a price range: refused, cart unmoved
            call("cart_add", product_id="B01MYTOKV8", quantity=2),
            call("cart_view"),
        ],
        ctx(kit),
        evidence(),
        0,
    )
    assert outs[0].cart.subtotal == 33.81
    assert outs[1].cart.subtotal == 71.94 and len(outs[1].cart.lines) == 2
    assert outs[2].is_error and outs[2].cart is None
    assert [(line.card.product_id, line.quantity) for line in outs[3].cart.lines] == [
        ("B01MYTOKV8", 3),
        ("B00M553N6G", 1),
    ]
    assert outs[3].cart.subtotal == 139.56
    view = json.loads(outs[4].content)
    assert outs[4].cart is None and view["cart"]["subtotal"] == 139.56
    assert set(outs[4].citable) == {"B01MYTOKV8", "B00M553N6G"}


def test_cart_add_a_partner_product_from_a_signed_report():
    kit = make_kit()
    state = with_report(kit, fixture_partner_products())
    turn = ctx(kit, state=state)
    [out] = run_tool_calls([call("cart_add", product_id="fx-p1")], turn, evidence(), 0)
    assert not out.is_error
    [line] = out.cart.lines
    assert (line.unit_price, line.label) == (42.0, "partner, today")
    assert line.card.merchant == "Skate Supply Co"
    assert json.loads(out.content)["cart"]["lines"][0]["merchant"] == "Skate Supply Co"
    assert out.citable == {"fx-p1": "partner"} and out.cards["fx-p1"].merchant == "Skate Supply Co"
    assert "previous_unit_price" not in json.loads(out.content)["added"]


def test_adding_more_reports_the_previous_unit_price_when_it_changed():
    kit = make_kit()
    cheaper = fixture_partner_products()[0].model_copy(deep=True)  # fx-p1
    cheaper.offers[0].price = 40.0
    earlier = with_report(kit, fixture_partner_products())
    [first] = run_tool_calls(
        [call("cart_add", product_id="fx-p1")], ctx(kit, state=earlier), evidence(), 0
    )
    assert first.cart.lines[0].unit_price == 42.0
    newer = PartnerReport(
        query_understood="helmet",
        records=[cheaper],
        text="Cheaper today.",
        created_at=datetime(2026, 12, 9, tzinfo=UTC),
        catalog_calls=1,
    )
    state = earlier.with_report(kit.services.signer.sign_report(newer)).with_cart(first.cart)
    [more] = run_tool_calls(
        [call("cart_add", product_id="fx-p1")], ctx(kit, state=state), evidence(), 0
    )
    assert json.loads(more.content)["added"] == {
        "product_id": "fx-p1",
        "title": cheaper.title,
        "quantity": 1,
        "previous_unit_price": 42.0,
    }
    [line] = more.cart.lines
    assert (line.quantity, line.unit_price, more.cart.subtotal) == (2, 40.0, 80.0)
    # The same price again: nothing to report.
    [same] = run_tool_calls(
        [call("cart_add", product_id="fx-p1")],
        ctx(kit, state=state.with_cart(more.cart)),
        evidence(),
        0,
    )
    assert "previous_unit_price" not in json.loads(same.content)["added"]


def test_refusals_come_back_with_their_reasons():
    kit = make_kit()
    state = with_report(kit, [used_only_partner()])
    cases = [
        (call("cart_add", product_id="B07944PNH6"), PRICE_RANGE),
        (call("cart_add", product_id="B07SPV6B1F"), NO_PRICE),
        (call("cart_add", product_id="nope"), UNKNOWN_PRODUCT),
        (call("cart_add", product_id="B000000000"), UNKNOWN_PRODUCT),
        (call("cart_add", product_id="fx-used"), NO_NEW_USD_OFFER),
        (call("cart_remove", product_id="B01MYTOKV8"), NOT_IN_CART),
    ]
    for tool_call, reason in cases:
        [out] = run_tool_calls([tool_call], ctx(kit, state=state), evidence(), 0)
        assert out.is_error and out.refused == "cart", tool_call
        assert error_of(out) == reason and out.summary == reason
        assert out.cart is None and out.citable == {} == out.cards and out.product_ids == []


def test_more_than_ten_of_one_product_is_refused_and_the_cart_kept():
    kit = make_kit()
    first, second = run_tool_calls(
        [
            call("cart_add", product_id="B01MYTOKV8", quantity=10),
            call("cart_add", product_id="B01MYTOKV8", quantity=1),
        ],
        ctx(kit),
        evidence(),
        0,
    )
    assert first.cart.lines[0].quantity == 10
    assert second.is_error and second.refused == "cart" and error_of(second) == LINE_FULL


def test_quantity_out_of_range_is_an_argument_error():
    kit = make_kit()
    for bad in [
        call("cart_add", product_id="B01MYTOKV8", quantity=0),
        call("cart_add", product_id="B01MYTOKV8", quantity=11),
        call("cart_remove", product_id="B01MYTOKV8", quantity=0),
        call("cart_add"),  # product_id is required
        call("cart_view", product_id="B01MYTOKV8"),  # takes no arguments
    ]:
        [out] = run_tool_calls([bad], ctx(kit), evidence(), 0)
        assert out.is_error and out.refused is None and out.cart is None
        assert error_of(out).startswith(f"Invalid arguments for {bad.name}")
    [eleven] = run_tool_calls(
        [call("cart_add", product_id="B01MYTOKV8", quantity=11)], ctx(kit), evidence(), 0
    )
    assert "quantity" in error_of(eleven)


def test_a_crash_while_looking_up_becomes_an_error_result(monkeypatch):
    kit = make_kit()

    def broken(ids):
        raise RuntimeError("database exploded at 10.0.0.1")

    monkeypatch.setattr(kit.services.retriever, "get_products", broken)
    first, second = run_tool_calls(
        [call("cart_add", product_id="B01MYTOKV8"), call("cart_view")], ctx(kit), evidence(), 0
    )
    assert first.is_error and error_of(first) == "cart_add failed" and first.cart is None
    assert not second.is_error and json.loads(second.content)["cart"]["lines"] == []


def test_a_slow_lookup_times_out_and_the_cart_moves_on(monkeypatch):
    kit = make_kit(settings=make_settings(tool_timeout_s=0.3))
    real = kit.services.retriever.get_products
    release = threading.Event()

    def slow(ids):
        if ids == ["B01MYTOKV8"]:
            release.wait(5)
        return real(ids)

    monkeypatch.setattr(kit.services.retriever, "get_products", slow)
    started = time.monotonic()
    try:
        first, second = run_tool_calls(
            [call("cart_add", product_id="B01MYTOKV8"), call("cart_add", product_id="B00M553N6G")],
            ctx(kit),
            evidence(),
            0,
        )
    finally:
        release.set()
    assert time.monotonic() - started < 2.0
    assert first.is_error and "took too long" in error_of(first) and first.cart is None
    assert second.cart.subtotal == 38.13 and len(second.cart.lines) == 1


# --- the step's other calls and the state's size -----------------------------------------------


def test_cart_calls_beside_ask_partners_are_refused(monkeypatch):
    search = fake_partner_search()
    kit = make_kit(partner_search=search)
    looked_up = spy_on_get_products(kit, monkeypatch)
    state = ConversationState().with_partners_on(1)
    add, partners, view = run_tool_calls(
        [
            call("cart_add", product_id="B01MYTOKV8"),
            call("ask_partners", request="helmet"),
            call("cart_view"),
        ],
        ctx(kit, state=state),
        evidence(),
        0,
    )
    assert not partners.is_error and partners.partner_report is not None
    for out in (add, view):
        assert out.is_error and out.refused == "cart_after_partners" and out.cart is None
        assert error_of(out) == CART_AFTER_PARTNERS
    assert looked_up == []  # the cart_add lookup never ran


def test_a_refused_ask_partners_does_not_hold_up_the_cart():
    kit = make_kit(partner_search=fake_partner_search())
    partners, add = run_tool_calls(
        [call("ask_partners", request="helmet"), call("cart_add", product_id="B01MYTOKV8")],
        ctx(kit),  # partners are off
        evidence(),
        0,
    )
    assert partners.refused == "partners_off"
    assert not add.is_error and add.cart.subtotal == 33.81


def test_a_cart_that_would_overflow_the_state_is_refused():
    empty = ConversationState()
    size = len(make_kit().services.signer.sign_state(empty).encode())
    kit = make_kit(settings=make_settings(max_state_bytes=size + 10))
    add, view = run_tool_calls(
        [call("cart_add", product_id="B01MYTOKV8"), call("cart_view")],
        ctx(kit, state=empty),
        evidence(),
        0,
    )
    assert add.is_error and add.refused == "state_full" and error_of(add) == STATE_FULL
    assert add.cart is None and add.citable == {}
    assert not view.is_error and json.loads(view.content)["cart"]["lines"] == []


def test_cart_remove_and_cart_view():
    kit = make_kit()
    state = holding(kit, ("B01MYTOKV8", 3), ("B00M553N6G", 1))
    outs = run_tool_calls(
        [
            call("cart_view"),
            call("cart_remove", product_id="B01MYTOKV8", quantity=1),
            call("cart_remove", product_id="B00M553N6G"),
            call("cart_view"),
        ],
        ctx(kit, state=state),
        evidence(),
        0,
    )
    view, fewer, gone, after = outs
    body = json.loads(view.content)
    assert view.cart is None and not view.is_error and body.keys() == {"cart"}
    assert [line["quantity"] for line in body["cart"]["lines"]] == [3, 1]
    assert body["cart"]["subtotal"] == 139.56 and body["cart"]["note"] == CART_NOTE
    assert view.citable == {"B01MYTOKV8": "project-2020", "B00M553N6G": "project-2020"}
    assert set(view.cards) == set(view.citable) and view.product_ids == ["B01MYTOKV8", "B00M553N6G"]
    assert view.summary == "2 products in the cart; cart total $139.56"
    assert json.loads(fewer.content)["removed"] == {
        "product_id": "B01MYTOKV8",
        "title": TITLES["B01MYTOKV8"],
        "quantity_removed": 1,
        "quantity_left": 2,
    }
    assert fewer.cart.subtotal == 105.75
    assert json.loads(gone.content)["removed"] == {
        "product_id": "B00M553N6G",
        "title": TITLES["B00M553N6G"],
        "quantity_removed": 1,
        "quantity_left": 0,
    }
    assert gone.cart.subtotal == 67.62 and gone.citable == {"B01MYTOKV8": "project-2020"}
    assert json.loads(after.content)["cart"]["subtotal"] == 67.62  # reads the running cart

    [emptied] = run_tool_calls(
        [call("cart_remove", product_id="B01MYTOKV8")],
        ctx(kit, state=ConversationState().with_cart(gone.cart)),
        evidence(),
        0,
    )
    assert emptied.cart == Cart() and emptied.summary.endswith("the cart is empty")
    assert emptied.citable == {} and emptied.product_ids == []
    [empty_view] = run_tool_calls([call("cart_view")], ctx(kit), evidence(), 0)
    assert empty_view.summary == "The cart is empty"


@pytest.mark.parametrize(
    ("tool_call", "label"),
    [
        (call("cart_add", product_id="B01MYTOKV8"), "Adding to your cart"),
        (call("cart_remove", product_id="B01MYTOKV8"), "Removing from your cart"),
        (call("cart_view"), "Checking your cart"),
    ],
)
def test_cart_step_labels(tool_call, label):
    assert step_label(tool_call) == label


def test_cart_tools_are_offered_in_both_modes_with_their_schemas():
    for partners_on in (False, True):
        specs = {t["function"]["name"]: t["function"] for t in tool_specs(partners_on=partners_on)}
        assert specs["cart_add"]["description"] == CART_ADD_DESCRIPTION
        assert specs["cart_remove"]["description"] == CART_REMOVE_DESCRIPTION
        assert specs["cart_view"]["description"] == CART_VIEW_DESCRIPTION
        add = specs["cart_add"]["parameters"]
        assert add["required"] == ["product_id"] and add["properties"]["quantity"]["default"] == 1
        assert add["properties"]["quantity"]["maximum"] == 10
        assert specs["cart_view"]["parameters"]["properties"] == {}

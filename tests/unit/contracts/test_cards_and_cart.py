"""ProductCard, CartLine and Cart (checkout backend plan, Task 1) and the cart tool inputs."""

import pytest
from pydantic import ValidationError

from nackshop.contracts.cards import ProductCard
from nackshop.contracts.cart import (
    CART_LABELS,
    MAX_CART_LINES,
    Cart,
    CartLine,
    cart_subtotal,
)
from nackshop.contracts.tools import CartAddInput, CartRemoveInput, CartViewInput, tool_schema

CARD = ProductCard(
    product_id="B01MYTOKV8",
    source="project-2020",
    title="Triple Eight helmet",
    price_low=33.81,
    price_high=33.81,
    price_raw="$33.81",
    listed_year=2020,
)
CARD_B = CARD.model_copy(
    update={"product_id": "B00M553N6G", "price_low": 38.13, "price_high": 38.13}
)
PARTNER = ProductCard(
    product_id="fx-p1",
    source="partner",
    title="Sweatsaver, Black",
    price_low=42.0,
    price_high=42.0,
    merchant="Skate Supply Co",
    offer_count=2,
    condition="new",
)


def line(card: ProductCard, quantity: int) -> CartLine:
    return CartLine(
        card=card,
        quantity=quantity,
        unit_price=card.price_low,
        label=CART_LABELS[card.source],
    )


def test_cart_labels_follow_the_source():
    assert CART_LABELS == {
        "project-2020": "2020 listing",
        "extended-2023": "2023 listing",
        "partner": "partner, today",
    }


def test_product_card_rules():
    ProductCard(product_id="B07SPV6B1F", source="project-2020", title="t", listed_year=2020)
    for bad in [
        dict(listed_year=2023),
        dict(merchant="X"),
        dict(price_high=None),
        dict(price_low=40.0),
        dict(product_id="fx-p1"),
        dict(price_low=0.0, price_high=0.0),
    ]:
        with pytest.raises(ValidationError):
            ProductCard(**(CARD.model_dump() | bad))
    for bad in [dict(listed_year=2020), dict(offer_count=None), dict(price_raw="$42")]:
        with pytest.raises(ValidationError):
            ProductCard(**(PARTNER.model_dump() | bad))


def test_catalog_card_without_a_year_or_with_partner_fields_is_refused():
    base = dict(product_id="B07SPV6B1F", source="extended-2023", title="t", listed_year=2023)
    ProductCard(**base)
    for bad in [
        dict(listed_year=None),
        dict(offer_count=1),
        dict(condition="new"),
        dict(inferred_fields=["price"]),
    ]:
        with pytest.raises(ValidationError):
            ProductCard(**(base | bad))


def test_product_card_dumps_every_field_and_forbids_extras():
    dumped = ProductCard(
        product_id="B07SPV6B1F", source="project-2020", title="t", listed_year=2020
    ).model_dump()
    assert dumped["price_low"] is None and dumped["inferred_fields"] == []
    assert set(dumped) == {
        "product_id", "source", "title", "price_low", "price_high", "price_raw", "listed_year",
        "image_url", "color_primary", "color_secondary", "merchant", "offer_count", "condition",
        "inferred_fields",
    }  # fmt: skip
    with pytest.raises(ValidationError):
        ProductCard(**(CARD.model_dump() | {"extra": 1}))


def test_cart_line_takes_its_price_and_label_from_the_card():
    CartLine(card=CARD, quantity=2, unit_price=33.81, label="2020 listing")
    CartLine(card=PARTNER, quantity=1, unit_price=42.0, label="partner, today")
    good = {"card": CARD, "quantity": 1, "unit_price": 33.81, "label": "2020 listing"}
    for bad in [
        dict(unit_price=34.0),
        dict(label="2023 listing"),
        dict(quantity=0),
        dict(quantity=11),
    ]:
        with pytest.raises(ValidationError):
            CartLine(**(good | bad))
    ranged = CARD.model_copy(update={"price_high": 49.99})
    with pytest.raises(ValidationError):
        CartLine(card=ranged, quantity=1, unit_price=33.81, label="2020 listing")
    unpriced = ProductCard(
        product_id="B07SPV6B1F", source="project-2020", title="t", listed_year=2020
    )
    with pytest.raises(ValidationError):
        CartLine(card=unpriced, quantity=1, unit_price=33.81, label="2020 listing")


def test_a_partner_line_needs_a_merchant():
    no_merchant = PARTNER.model_copy(update={"merchant": None})  # copy skips validation
    with pytest.raises(ValidationError):
        CartLine(card=no_merchant, quantity=1, unit_price=42.0, label="partner, today")


def test_cart_subtotal_is_computed_to_the_cent():
    cart = Cart.from_lines([line(CARD, 2), line(CARD_B, 1)])
    assert cart.subtotal == 105.75
    dime = CARD.model_copy(update={"price_low": 0.1, "price_high": 0.1})
    assert Cart.from_lines([line(dime, 3)]).subtotal == 0.3
    assert cart_subtotal(cart.lines) == 105.75
    with pytest.raises(ValidationError):
        Cart(lines=cart.lines, subtotal=105.76)


def test_cart_subtotal_rounds_half_up():
    half = CARD.model_copy(update={"price_low": 0.125, "price_high": 0.125})
    assert cart_subtotal([line(half, 1)]) == 0.13


def test_cart_limits_and_one_line_per_product():
    many = [
        line(CARD.model_copy(update={"product_id": f"B{n:09d}"}), 1)
        for n in range(MAX_CART_LINES + 1)
    ]
    Cart.from_lines(many[:MAX_CART_LINES])
    with pytest.raises(ValidationError):
        Cart.from_lines(many)
    with pytest.raises(ValidationError):
        Cart.from_lines([line(CARD, 1), line(CARD, 2)])


def test_empty_cart_and_json_round_trip():
    assert Cart() == Cart(lines=[], subtotal=0.0)
    cart = Cart.from_lines([line(CARD, 1), line(PARTNER, 1)])
    assert Cart.model_validate_json(cart.model_dump_json()) == cart


def test_cart_tool_inputs():
    assert CartAddInput(product_id="B01MYTOKV8").quantity == 1
    assert CartRemoveInput(product_id="B01MYTOKV8").quantity is None
    for bad in [
        lambda: CartAddInput(product_id="x", quantity=0),
        lambda: CartAddInput(product_id="x", quantity=11),
        lambda: CartAddInput(product_id=""),
        lambda: CartRemoveInput(product_id="x", quantity=0),
        lambda: CartViewInput(product_id="x"),
    ]:
        with pytest.raises(ValidationError):
            bad()
    assert tool_schema(CartViewInput)["properties"] == {}

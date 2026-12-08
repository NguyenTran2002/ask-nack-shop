"""The simulated cart (design Section 7; decision F31).

A line's price is provably its card's one price, and the subtotal is computed in code to the
cent. The model never states a cart price. `subtotal` is a stored field, not a `computed_field`:
with `extra="forbid"`, a computed field would make the signed state fail to parse its own JSON.
"""

from collections.abc import Sequence
from decimal import ROUND_HALF_UP, Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from nackshop.contracts.cards import CardSource, ProductCard

CartLabel = Literal["2020 listing", "2023 listing", "partner, today"]

CART_LABELS: dict[CardSource, CartLabel] = {
    "project-2020": "2020 listing",
    "extended-2023": "2023 listing",
    "partner": "partner, today",
}

MAX_CART_LINES = 20
MAX_LINE_QUANTITY = 10


class CartLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    card: ProductCard
    quantity: int = Field(ge=1, le=MAX_LINE_QUANTITY)
    unit_price: float = Field(gt=0, allow_inf_nan=False)
    label: CartLabel

    @model_validator(mode="after")
    def _priced_by_its_card(self) -> Self:
        if self.label != CART_LABELS[self.card.source]:
            raise ValueError(f"label {self.label!r} does not match the card's source")
        if not (self.unit_price == self.card.price_low == self.card.price_high):
            raise ValueError("unit_price is not the card's one price")
        if self.card.source == "partner" and not self.card.merchant:
            raise ValueError("a partner line needs a merchant")
        return self


def cart_subtotal(lines: Sequence[CartLine]) -> float:
    """The sum of unit_price x quantity, in decimal arithmetic, rounded half up to the cent."""
    total = sum((Decimal(str(line.unit_price)) * line.quantity for line in lines), Decimal(0))
    return float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


class Cart(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lines: list[CartLine] = Field(default_factory=list, max_length=MAX_CART_LINES)
    subtotal: float = Field(default=0.0, ge=0, allow_inf_nan=False)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ids = [line.card.product_id for line in self.lines]
        if len(ids) != len(set(ids)):
            raise ValueError("a cart has one line per product")
        if Decimal(str(self.subtotal)) != Decimal(str(cart_subtotal(self.lines))):
            raise ValueError("subtotal is not the sum of the lines to the cent")
        return self

    @classmethod
    def from_lines(cls, lines: Sequence[CartLine]) -> Self:
        return cls(lines=list(lines), subtotal=cart_subtotal(lines))

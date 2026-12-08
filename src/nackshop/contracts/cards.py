"""The product card: what the UI shows for a product a reply cites (design Section 7).

One shape for a catalog product and a partner product. A card carries at most one price, as a
low and a high that are equal when the product has a single price; a card with a range (or no
price) cannot go in a cart (see `nackshop.contracts.cart`).
"""

import re
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from nackshop.contracts.colors import Color
from nackshop.contracts.products import LISTED_YEAR, PRODUCT_ID_PATTERN, Catalog

CardSource = Catalog | Literal["partner"]

_ASIN = re.compile(PRODUCT_ID_PATTERN)


class ProductCard(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: str = Field(min_length=1)
    source: CardSource
    title: str
    price_low: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    price_high: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    price_raw: str | None = None
    listed_year: int | None = None
    image_url: str | None = None
    color_primary: Color | None = None
    color_secondary: Color | None = None
    merchant: str | None = None
    offer_count: int | None = Field(default=None, ge=0)
    condition: Literal["new", "used", "refurbished", "unknown"] | None = None
    inferred_fields: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if (self.price_low is None) != (self.price_high is None):
            raise ValueError("price_low and price_high are both set or both None")
        if self.price_low is not None and self.price_high is not None:
            if self.price_low > self.price_high:
                raise ValueError("price_low is above price_high")
        if self.source == "partner":
            if self.listed_year is not None:
                raise ValueError("a partner card has no listed_year")
            if self.price_raw is not None:
                raise ValueError("a partner card has no price_raw")
            if self.offer_count is None:
                raise ValueError("a partner card needs offer_count")
            return self
        if not _ASIN.match(self.product_id):
            raise ValueError("a catalog card's product_id is an ASIN")
        if self.listed_year != LISTED_YEAR[self.source]:
            raise ValueError(f"a {self.source} card's listed_year is {LISTED_YEAR[self.source]}")
        if (
            self.merchant is not None
            or self.offer_count is not None
            or self.condition is not None
            or self.inferred_fields
        ):
            raise ValueError(
                "a catalog card has no merchant, offer_count, condition or inferred_fields"
            )
        return self

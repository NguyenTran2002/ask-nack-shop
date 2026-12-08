"""The product record, the same shape for both catalogs (ARCHITECTURE.md 4.3).

A record holds source fields only, cleaned mechanically. Anything a model derives (colors) lives in
its own table (`nackshop.contracts.colors`). Every field but `id`, `catalog` and `title` may be
missing: a sparse 2020 listing with no price, category, age or photo is still a valid record.
"""

from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Catalog = Literal["project-2020", "extended-2023"]

# The year each catalog's prices were listed. Prices are always shown with it ("$99.95, 2020
# listing"), never adjusted for inflation.
LISTED_YEAR: dict[Catalog, int] = {"project-2020": 2020, "extended-2023": 2023}

# An ASIN: ten upper-case letters or digits (both catalogs).
PRODUCT_ID_PATTERN = r"^[A-Z0-9]{10}$"


class Price(BaseModel):
    """A listed price in US dollars. A single price has `low == high`; a range has `low < high`."""

    model_config = ConfigDict(extra="forbid")

    low: float = Field(gt=0, allow_inf_nan=False)
    high: float = Field(gt=0, allow_inf_nan=False)
    raw: str  # the source text, verbatim (e.g. "$5.00 - $12.50")
    listed_year: int  # must match the record's catalog (LISTED_YEAR)
    currency: Literal["USD"] = "USD"

    @model_validator(mode="after")
    def _low_not_above_high(self) -> Self:
        if self.low > self.high:
            raise ValueError(f"low ({self.low}) is above high ({self.high})")
        return self


class Age(BaseModel):
    """The manufacturer's recommended age, in months; one bound may be open ("3 years and up")."""

    model_config = ConfigDict(extra="forbid")

    min_months: int | None = Field(ge=0)
    max_months: int | None = Field(ge=0)
    raw: str  # the source text, verbatim

    @model_validator(mode="after")
    def _bounds(self) -> Self:
        if self.min_months is None and self.max_months is None:
            raise ValueError("an age needs min_months, max_months or both")
        if (
            self.min_months is not None
            and self.max_months is not None
            and self.min_months > self.max_months
        ):
            raise ValueError(
                f"min_months ({self.min_months}) is above max_months ({self.max_months})"
            )
        return self


class ProductRecord(BaseModel):
    """One product from either catalog."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=PRODUCT_ID_PATTERN)  # the ASIN
    catalog: Catalog
    title: str
    category_path: list[str] = Field(default_factory=list)  # top level first
    price: Price | None = None
    age: Age | None = None
    brand: str | None = None  # 2023 `store`; empty for 2020
    rating: float | None = Field(default=None, ge=0, le=5)  # 2023 only
    rating_count: int | None = Field(default=None, ge=0)  # 2023 only
    about: str | None = None
    specs: str | None = None  # verbatim text
    description: str | None = None
    main_image_url: str | None = None  # ARCHITECTURE.md 4.4
    source_url: str | None = None
    extras: dict[str, Any] = Field(default_factory=dict)  # anything else, named

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("title is blank")
        return value

    @model_validator(mode="after")
    def _price_year_matches_catalog(self) -> Self:
        expected = LISTED_YEAR[self.catalog]
        if self.price is not None and self.price.listed_year != expected:
            raise ValueError(
                f"price.listed_year is {self.price.listed_year}, but {self.catalog} prices "
                f"are {expected} listings"
            )
        return self

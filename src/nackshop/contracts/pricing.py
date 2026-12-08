"""Price statistics and the comparables judge (ARCHITECTURE.md 7.3 and 7.5).

The judge labels candidates; plain code computes the numbers from the kept listings, refuses
below MIN_COMPARABLES, and never mixes new with used or one listing year with another.
"""

from typing import Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from nackshop.contracts.products import LISTED_YEAR, PRODUCT_ID_PATTERN

ComparableLabel = Literal[
    "same_new",  # the same product, new
    "same_used",  # the same product, used or refurbished
    "same_bundle",  # the same product in a bundle
    "comparable",  # a comparable alternative
    "different_model",
    "accessory",
    "not_comparable",
    "unclear",
]
COMPARABLE_LABELS: tuple[str, ...] = get_args(ComparableLabel)

MAX_JUDGE_CANDIDATES = 50  # candidates per judge call
MIN_COMPARABLES = 3  # fewer kept listings than this: refuse


class Listing(BaseModel):
    """One priced listing, from our catalogs or a partner, as the judge sees it. `listed_year`
    is its catalog's listing year (LISTED_YEAR: 2020 or 2023), or None for a partner's live
    price."""

    model_config = ConfigDict(extra="forbid")

    listing_id: str = Field(min_length=1)  # a product ID, or a partner offer's ID
    title: str
    price: float = Field(gt=0, allow_inf_nan=False)
    source: Literal["project-2020", "extended-2023", "partner"]
    listed_year: int | None
    condition_hint: str | None = None  # e.g. "Used - Like New", as the source says it
    url: str | None = None

    @model_validator(mode="after")
    def _year_matches_source(self) -> Self:
        expected = None if self.source == "partner" else LISTED_YEAR[self.source]
        if self.listed_year != expected:
            raise ValueError(
                f"listed_year is {self.listed_year}, but {self.source} listings carry {expected}"
            )
        return self


class JudgedListing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    listing_id: str = Field(min_length=1)
    label: ComparableLabel
    reason: str  # a few words


class PriceStatsRequest(BaseModel):
    """The `price_stats` tool's input. `context` may shape what counts as comparable (needs,
    constraints), never the prices."""

    model_config = ConfigDict(extra="forbid")

    product_id: str = Field(pattern=PRODUCT_ID_PATTERN)
    context: str | None = None


class PriceStats(BaseModel):
    """Statistics over the kept listings: all new or all used (`basis`), and all from one listing
    year (`listed_year`: 2020 or 2023 for our catalogs, None for partners' live prices), so every
    number is shown with its year. A PriceStats never mixes new with used, nor one year with
    another. When `refused` says why there are none, the three numbers are None.

    The 2020-to-2023 change for one product is not a PriceStats: it comes from `get_products`
    (both records) plus `calculate`."""

    model_config = ConfigDict(extra="forbid")

    basis: Literal["new", "used"] | None
    listed_year: int | None  # the listing year of every kept listing
    count: int = Field(ge=0)  # the number of kept listings
    lowest: float | None = Field(gt=0, allow_inf_nan=False)
    median: float | None = Field(gt=0, allow_inf_nan=False)
    highest: float | None = Field(gt=0, allow_inf_nan=False)
    kept_ids: list[str]
    refused: str | None

    @field_validator("listed_year")
    @classmethod
    def _a_catalog_year(cls, value: int | None) -> int | None:
        if value is not None and value not in LISTED_YEAR.values():
            raise ValueError(
                f"listed_year is {value}, not a catalog's listing year "
                f"({sorted(LISTED_YEAR.values())}) or None"
            )
        return value

    @model_validator(mode="after")
    def _numbers_follow_refusal(self) -> Self:
        numbers = (self.lowest, self.median, self.highest)
        if self.count != len(self.kept_ids):
            raise ValueError(f"count ({self.count}) is not the number of kept_ids")
        if self.refused is not None:
            if not self.refused.strip():
                raise ValueError("refused is blank")
            if any(number is not None for number in numbers):
                raise ValueError("refused stats carry no lowest, median or highest")
            return self
        if self.basis is None or any(number is None for number in numbers):
            raise ValueError("stats that are not refused need a basis, lowest, median and highest")
        if self.count < MIN_COMPARABLES:
            raise ValueError(
                f"{self.count} kept listings is below {MIN_COMPARABLES}: the stats must be refused"
            )
        if not self.lowest <= self.median <= self.highest:
            raise ValueError("lowest <= median <= highest does not hold")
        return self

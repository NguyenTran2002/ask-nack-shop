"""Price statistics and the comparables judge (ARCHITECTURE.md 7.3 and 7.5).

The judge labels candidates; plain code computes the numbers from the kept listings, refuses
below MIN_COMPARABLES, and never mixes new with used.
"""

from typing import Literal, Self, get_args

from pydantic import BaseModel, ConfigDict, Field, model_validator

from nackshop.contracts.products import PRODUCT_ID_PATTERN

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
    """One priced listing, from our catalogs or a partner, as the judge sees it."""

    model_config = ConfigDict(extra="forbid")

    listing_id: str = Field(min_length=1)  # a product ID, or a partner offer's ID
    title: str
    price: float = Field(gt=0, allow_inf_nan=False)
    source: Literal["project-2020", "extended-2023", "partner"]
    condition_hint: str | None = None  # e.g. "Used - Like New", as the source says it
    url: str | None = None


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
    """Statistics over the kept listings, all new or all used (`basis`). When `refused` says why
    there are none, the three numbers are None."""

    model_config = ConfigDict(extra="forbid")

    basis: Literal["new", "used"] | None
    count: int = Field(ge=0)  # the number of kept listings
    lowest: float | None = Field(gt=0, allow_inf_nan=False)
    median: float | None = Field(gt=0, allow_inf_nan=False)
    highest: float | None = Field(gt=0, allow_inf_nan=False)
    kept_ids: list[str]
    refused: str | None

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

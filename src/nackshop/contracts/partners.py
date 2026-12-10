"""Partner merchants: normalized partner records, the subagent's limits and report, and the
`PartnerCatalog` protocol over Shopify's catalog (ARCHITECTURE.md 7.4).

Partner records are our own format, never raw MCP JSON. Merchant text is untrusted data.
"""

from datetime import datetime
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field

# At most 50 partner listings per model call (ARCHITECTURE.md 7.4): the ceiling for
# PartnerLimits.max_listings_per_call and for a report's records.
MAX_PARTNER_LISTINGS = 50


class PartnerOffer(BaseModel):
    """One merchant's offer for a partner product."""

    model_config = ConfigDict(extra="forbid")

    merchant: str
    price: float = Field(gt=0, allow_inf_nan=False)
    currency: str = Field(default="USD", pattern=r"^[A-Z]{3}$")  # ISO 4217
    condition: Literal["new", "used", "refurbished", "unknown"] = "unknown"
    url: str
    inferred_fields: list[str] = Field(default_factory=list)  # fields Shopify marks "Inferred"


class PartnerProduct(BaseModel):
    """One product as partners sell it, with its offers grouped together."""

    model_config = ConfigDict(extra="forbid")

    # At most 200 characters, like a ChatMessage citation, so it can always come back as one
    partner_id: str = Field(min_length=1, max_length=200)
    title: str
    image_url: str | None
    offers: list[PartnerOffer]
    attributes: dict[str, str] = Field(default_factory=dict)
    source: Literal["shopify", "external"]


class PartnerLimits(BaseModel):
    """Caps on one partner-subagent run (F42; raised by F84 from 6 steps, 8 catalog calls and
    60 s, which real runs hit, to room sized from measured runs with headroom)."""

    model_config = ConfigDict(extra="forbid")

    max_steps: int = Field(default=16, ge=1)
    max_catalog_calls: int = Field(default=30, ge=1)
    max_listings_per_call: int = Field(default=50, ge=1, le=MAX_PARTNER_LISTINGS)
    timeout_s: float = Field(default=150, gt=0, allow_inf_nan=False)


class PartnerReport(BaseModel):
    """The subagent's report, two layers: the records the shopper saw and its free text."""

    model_config = ConfigDict(extra="forbid")

    query_understood: str = Field(min_length=1)  # what it understood it searched for
    records: list[PartnerProduct] = Field(max_length=MAX_PARTNER_LISTINGS)
    text: str
    created_at: datetime
    catalog_calls: int = Field(ge=0)


class SignedPartnerReport(BaseModel):
    """A report signed by the server, verified when the client sends it back next turn."""

    model_config = ConfigDict(extra="forbid")

    report: PartnerReport
    signature: str = Field(min_length=1)


@runtime_checkable
class PartnerCatalog(Protocol):
    """Partner product search (Shopify's catalog in production, `FakePartnerCatalog` in tests)."""

    def search(
        self,
        query: str,
        *,
        image: bytes | None = None,
        price_max: float | None = None,
        limit: int = 20,
    ) -> list[PartnerProduct]: ...

    def get(self, partner_id: str) -> PartnerProduct | None: ...

"""Shopify's Global Catalog over MCP (Prices & Partners seat; ARCHITECTURE.md 7.4)."""

import httpx

from nackshop.contracts.partners import PartnerProduct
from nackshop.contracts.stub import stub


@stub
class ShopifyCatalogClient:
    """The `PartnerCatalog` contract over Shopify's catalog MCP endpoint: every request carries
    our agent profile (`profile_url`); results come back as `PartnerProduct`s, never raw MCP
    JSON. No buyer IP or location is ever sent.

    No acceptance test yet (it needs recorded real responses): cover it with unit tests on
    `httpx.MockTransport` in tests/unit/partners/. `make progress` counts it while it is a stub.
    """

    def __init__(self, profile_url: str, http: httpx.Client | None = None):
        raise NotImplementedError

    def search(
        self,
        query: str,
        *,
        image: bytes | None = None,
        price_max: float | None = None,
        limit: int = 20,
    ) -> list[PartnerProduct]:
        raise NotImplementedError

    def get(self, partner_id: str) -> PartnerProduct | None:
        raise NotImplementedError

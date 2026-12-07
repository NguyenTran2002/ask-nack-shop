"""`FakePartnerCatalog` (the `PartnerCatalog` contract, in memory) and eight synthetic partner
products. Every merchant, URL and price here is made up (`.example` domains)."""

from typing import Any

from nackshop.contracts.partners import PartnerOffer, PartnerProduct

# Two of the fixture partner products are the same universal product (Shopify groups one item's
# listings across merchants): both carry this value under UNIVERSAL_PRODUCT_KEY, and between them
# they have new and used offers.
UNIVERSAL_PRODUCT_KEY = "universal_product_id"
SHARED_UNIVERSAL_PRODUCT = "fixture-up-triple-eight-sweatsaver"


class FakePartnerCatalog:
    """Partner search over a fixed list of products.

    - `search`: products whose title contains `query` (case-insensitive substring; an empty
      query matches everything), keeping only those with at least one offer at or under
      `price_max` when it is given, at most `limit`, in list order. `image` is accepted and
      ignored.
    - `get`: the product with that `partner_id`, or None.

    Both return copies. `.calls` counts every catalog call (search and get), the unit
    `PartnerLimits.max_catalog_calls` caps; `.requests` records each one.
    """

    def __init__(self, products: list[PartnerProduct]):
        ids = [product.partner_id for product in products]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate partner_id in FakePartnerCatalog products")
        self.products = list(products)
        self.calls = 0
        self.requests: list[dict[str, Any]] = []

    def search(
        self,
        query: str,
        *,
        image: bytes | None = None,
        price_max: float | None = None,
        limit: int = 20,
    ) -> list[PartnerProduct]:
        self.calls += 1
        self.requests.append(
            {
                "method": "search",
                "query": query,
                "image": image is not None,
                "price_max": price_max,
                "limit": limit,
            }
        )
        needle = query.strip().lower()
        hits = [
            product
            for product in self.products
            if needle in product.title.lower()
            and (price_max is None or any(offer.price <= price_max for offer in product.offers))
        ]
        return [product.model_copy(deep=True) for product in hits[: max(limit, 0)]]

    def get(self, partner_id: str) -> PartnerProduct | None:
        self.calls += 1
        self.requests.append({"method": "get", "partner_id": partner_id})
        for product in self.products:
            if product.partner_id == partner_id:
                return product.model_copy(deep=True)
        return None


def fixture_partner_products() -> list[PartnerProduct]:
    """Eight synthetic partner products (fresh objects each call). `fx-p1` and `fx-p2` share
    SHARED_UNIVERSAL_PRODUCT (the Triple Eight helmet of the 2020 comparables group) and carry
    new and used offers; the rest cover a range, an accessory, a refurbished and an unknown
    condition, an inferred field, a missing image and an external source."""
    shared = {UNIVERSAL_PRODUCT_KEY: SHARED_UNIVERSAL_PRODUCT}
    return [
        PartnerProduct(
            partner_id="fx-p1",
            title="Triple Eight Sweatsaver Liner Skateboarding Helmet, All Black, Small",
            image_url="https://cdn.partner.example/fx-p1.jpg",
            offers=[
                PartnerOffer(
                    merchant="Skate Supply Co",
                    price=42.00,
                    condition="new",
                    url="https://skate-supply.example/products/triple-eight-sweatsaver-black-s",
                ),
                PartnerOffer(
                    merchant="Second Lap Sports",
                    price=24.50,
                    condition="used",
                    url="https://second-lap.example/listing/8841",
                ),
            ],
            attributes=shared | {"color": "Black", "size": "Small"},
            source="shopify",
        ),
        PartnerProduct(
            partner_id="fx-p2",
            title="Triple Eight Sweatsaver Helmet - Black Rubber (Small)",
            image_url="https://cdn.partner.example/fx-p2.jpg",
            offers=[
                PartnerOffer(
                    merchant="Ramp Life",
                    price=39.95,
                    condition="new",
                    url="https://ramp-life.example/products/sweatsaver-helmet-black",
                ),
                PartnerOffer(
                    merchant="Board Swap",
                    price=21.00,
                    condition="used",
                    url="https://board-swap.example/items/sweatsaver-small",
                ),
            ],
            attributes=shared | {"color": "Black", "size": "Small"},
            source="shopify",
        ),
        PartnerProduct(
            partner_id="fx-p3",
            title="Kids Multi-Sport Helmet with Rear Light, Blue",
            image_url="https://cdn.partner.example/fx-p3.jpg",
            offers=[
                PartnerOffer(
                    merchant="Little Riders",
                    price=44.99,
                    condition="new",
                    url="https://little-riders.example/products/multi-sport-helmet-blue",
                ),
            ],
            attributes={"color": "Blue"},
            source="shopify",
        ),
        PartnerProduct(
            partner_id="fx-p4",
            title="Skateboard Helmet Sticker Pack (24 vinyl stickers)",
            image_url="https://cdn.partner.example/fx-p4.jpg",
            offers=[
                PartnerOffer(
                    merchant="Sticker Barn",
                    price=6.99,
                    condition="new",
                    url="https://sticker-barn.example/products/helmet-stickers-24",
                ),
            ],
            source="shopify",
        ),
        PartnerProduct(
            partner_id="fx-p5",
            title="Wooden Rainbow Stacker, 7 Pieces",
            image_url=None,
            offers=[
                PartnerOffer(
                    merchant="Maple & Pine Toys",
                    price=29.00,
                    condition="new",
                    url="https://maple-pine.example/products/rainbow-stacker-7",
                ),
                PartnerOffer(
                    merchant="Toy Exchange",
                    price=17.50,
                    condition="unknown",
                    url="https://toy-exchange.example/rainbow-stacker",
                    inferred_fields=["condition"],
                ),
            ],
            source="shopify",
        ),
        PartnerProduct(
            partner_id="fx-p6",
            title="Glow-in-the-Dark Solar System Jigsaw Puzzle, 500 Pieces",
            image_url="https://cdn.partner.example/fx-p6.jpg",
            offers=[
                PartnerOffer(
                    merchant="Puzzle Attic",
                    price=18.50,
                    condition="new",
                    url="https://puzzle-attic.example/products/solar-system-500",
                ),
            ],
            attributes={"pieces": "500"},
            source="shopify",
        ),
        PartnerProduct(
            partner_id="fx-p7",
            title="Adjustable Inline Skates for Kids, Green, Sizes 1-4",
            image_url="https://cdn.partner.example/fx-p7.jpg",
            offers=[
                PartnerOffer(
                    merchant="Wheel World",
                    price=59.99,
                    condition="new",
                    url="https://wheel-world.example/products/kids-inline-green",
                ),
                PartnerOffer(
                    merchant="Wheel World Outlet",
                    price=41.00,
                    condition="refurbished",
                    url="https://outlet.wheel-world.example/products/kids-inline-green",
                ),
            ],
            attributes={"color": "Green"},
            source="external",
        ),
        PartnerProduct(
            partner_id="fx-p8",
            title="Plush Moth Toy with Red Eyes, 12 inch",
            image_url="https://cdn.partner.example/fx-p8.jpg",
            offers=[
                PartnerOffer(
                    merchant="Cryptid Cuddles",
                    price=16.00,
                    condition="new",
                    url="https://cryptid-cuddles.example/products/moth-plush-12",
                ),
            ],
            source="shopify",
        ),
    ]

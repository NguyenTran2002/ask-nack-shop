"""Run one Shopify catalog query for Kevin's first exploration mission.

Run from the repository root:
    uv run python reports/partners/shopify_first_query.py

Reference: https://shopify.dev/docs/agents/catalog/global-catalog
This is an exploration script, not the production ShopifyCatalogClient.
"""

import argparse
import json
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import httpx

ENDPOINT = "https://catalog.shopify.com/api/ucp/mcp"
# Shopify's example profile is permitted for exploration only by our seat guide.
EXPLORATION_PROFILE = (
    "https://shopify.dev/ucp/agent-profiles/examples/2026-08-25/valid-with-capabilities.json"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--query", default="KitchenAid stand mixer")
    parser.add_argument("--limit", type=int, choices=range(1, 11), default=5)
    args = parser.parse_args()

    # Send a product query, with no buyer address, location, IP field, or credentials.
    request = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "search_catalog",
            "arguments": {
                "meta": {"ucp-agent": {"profile": EXPLORATION_PROFILE}},
                "catalog": {
                    "query": args.query,
                    "pagination": {"limit": args.limit},
                },
            },
        },
    }
    print(f"Query: {args.query}", flush=True)
    print("Sending one search_catalog request; no LLM call.", flush=True)
    started_at = datetime.now(UTC)
    # No automatic retries: a failed request remains a measured failed attempt.
    with httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0)) as client:
        started = time.perf_counter()
        try:
            response = client.post(
                ENDPOINT,
                json=request,
                headers={"Accept": "application/json", "User-Agent": "NACK-exploration/0.1"},
            )
        except httpx.RequestError as exc:
            elapsed = time.perf_counter() - started
            raise SystemExit(
                f"Request failed after {elapsed:.3f}s: {exc}\n"
                "No catalog result was obtained. Run this command in your Mac terminal."
            ) from exc
    elapsed = time.perf_counter() - started
    print(f"HTTP status: {response.status_code}; elapsed: {elapsed:.3f}s")
    if not response.is_success:
        print(response.text[:4000])
        raise SystemExit("Shopify returned an HTTP error; do not count this as a successful query.")

    try:
        body = response.json()
    except ValueError as exc:
        print(response.text[:4000])
        raise SystemExit("Expected a JSON response from the catalog endpoint.") from exc
    if "error" in body or body.get("result", {}).get("isError"):
        print(json.dumps(body, ensure_ascii=False, indent=2))
        raise SystemExit("The catalog tool returned an error.")

    result = body.get("result", {})
    catalog = result.get("structuredContent")
    if not isinstance(catalog, dict) or not isinstance(catalog.get("products"), list):
        print(json.dumps(body, ensure_ascii=False, indent=2))
        raise SystemExit("Unexpected response shape; inspect it before interpreting the result.")
    if catalog.get("ucp", {}).get("status") not in (None, "success"):
        print(json.dumps(catalog.get("messages", []), ensure_ascii=False, indent=2))
        raise SystemExit("Catalog status is not success; inspect the messages.")

    products = catalog["products"]
    variants = [variant for product in products for variant in product.get("variants", [])]
    # Save only measurements and field names, not a persistent copy of merchant listings.
    # Catalog guidance limits caching: prices/availability 10 minutes, metadata 24 hours.
    metrics = {
        "requested_at": started_at.isoformat(),
        "endpoint": ENDPOINT,
        "query": args.query,
        "requested_limit": args.limit,
        "http_status": response.status_code,
        "elapsed_seconds": round(elapsed, 6),
        "response_bytes": len(response.content),
        "product_count": len(products),
        "variant_count": len(variants),
        "variants_per_product": [len(p.get("variants", [])) for p in products],
        "distinct_sellers_per_product": [
            len({v["seller"]["id"] for v in p.get("variants", []) if v.get("seller", {}).get("id")})
            for p in products
        ],
        "distinct_seller_count": len(
            {v["seller"]["id"] for v in variants if v.get("seller", {}).get("id")}
        ),
        "variants_missing_seller_id": sum(not v.get("seller", {}).get("id") for v in variants),
        "catalog_fields": sorted(catalog),
        "product_field_presence_counts": dict(Counter(key for p in products for key in p)),
        "variant_field_presence_counts": dict(Counter(key for v in variants for key in v)),
        "has_next_page": catalog.get("pagination", {}).get("has_next_page"),
        "message_codes": [message.get("code") for message in catalog.get("messages", [])],
    }
    output_dir = Path(__file__).resolve().parents[2] / "data" / "partners"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / f"shopify-query-{started_at:%Y%m%dT%H%M%S%fZ}-metrics.json"
    output.write_text(json.dumps(metrics, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    print(f"Measurements saved: {output}")

    # Inspect actual returned values now; prices are raw minor units, not dollar amounts.
    print("\nProduct preview (up to three variants per product; prices use minor currency units):")
    for product in products:
        print(f"\n{product.get('title')} | {product.get('id')}")
        for variant in product.get("variants", [])[:3]:
            preview = {
                "title": variant.get("title"),
                "seller_name": variant.get("seller", {}).get("name"),
                "seller_id": variant.get("seller", {}).get("id"),
                "price": variant.get("price"),
                "condition": variant.get("condition"),
                "url": variant.get("url"),
            }
            print(json.dumps(preview, ensure_ascii=False, indent=2))
    print("\nCondition is marked Inferred by Shopify; it is not verified merchant ground truth.")
    if not products:
        print("The request succeeded with zero products; that is not a connectivity failure.")


if __name__ == "__main__":
    main()

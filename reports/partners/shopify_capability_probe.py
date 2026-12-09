"""Bounded, live integration checks for Kevin's first mission (no LLM or checkout).

Run from the repo root: uv run python reports/partners/shopify_capability_probe.py
Writes results.json and summary.md below data/partners/capability-<UTC timestamp>/.
Merchant responses/photos stay in memory; saved evidence contains field paths, counts
and check outcomes, not a reusable listing database. Empty/missing evidence never passes.
"""

import base64
import json
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

ENDPOINT = "https://catalog.shopify.com/api/ucp/mcp"
PROFILE = "https://shopify.dev/ucp/agent-profiles/examples/2026-08-25/valid-with-capabilities.json"
MAX_CALLS = 24
MAX_IMAGE_BYTES = 5 * 1024 * 1024


def field_profile(value: object) -> dict:
    """Describe every observed path; presence denominators count immediate parents."""
    rows = {}

    def visit(item, path, parent):
        row = rows.setdefault(path, {"parent": parent, "present": 0, "nulls": 0, "types": {}})
        row["present"] += 1
        row["nulls"] += item is None
        kind = type(item).__name__
        row["types"][kind] = row["types"].get(kind, 0) + 1
        if isinstance(item, dict):
            for key, child in item.items():
                visit(child, f"{path}.{key}", path)
        elif isinstance(item, list):
            for child in item:
                visit(child, f"{path}[]", path)

    visit(value, "$", None)
    for row in rows.values():
        parent = row.pop("parent")
        row["parent_occurrences"] = rows[parent]["present"] if parent else 1
    return dict(sorted(rows.items()))


def products_in(data: dict) -> list[dict]:
    if isinstance(data.get("products"), list):
        products = data["products"]
    elif isinstance(data.get("product"), dict):
        products = [data["product"]]
    else:
        raise ValueError("Missing products list or product object")
    if not all(isinstance(p, dict) and isinstance(p.get("variants", []), list) for p in products):
        raise ValueError("Malformed product/variants")
    if not all(isinstance(v, dict) for p in products for v in p.get("variants", [])):
        raise ValueError("Malformed variant")
    return products


def inventory(products: list[dict]) -> dict:
    variants = [v for p in products for v in p.get("variants", [])]
    return {
        "products": len(products),
        "variants": len(variants),
        "variants_per_product": [len(p.get("variants", [])) for p in products],
        "sellers_per_product": [
            len({v.get("seller", {}).get("id") for v in p.get("variants", [])} - {None})
            for p in products
        ],
        "distinct_sellers": len({v.get("seller", {}).get("id") for v in variants} - {None}),
        "currencies": dict(Counter((v.get("price") or {}).get("currency") for v in variants)),
        "conditions_inferred": dict(Counter(c for v in variants for c in v.get("condition", []))),
    }


def filter_check(products: list[dict], kind: str) -> dict:
    """Check available response evidence, not catalog-wide correctness or recall."""
    outcomes = Counter()
    for product in products:
        values = []
        variants = product.get("variants", [])
        if kind == "price":
            for variant in variants:
                price = variant.get("price") or {}
                amount = price.get("amount")
                values.append(
                    5000 <= amount <= 40000
                    if price.get("currency") == "USD" and type(amount) is int
                    else None
                )
        elif kind == "rating":
            for variant in variants:
                rating = variant.get("rating") or {}
                score, count = rating.get("value"), rating.get("count")
                values.append(
                    score >= 4 and count >= 1
                    if isinstance(score, (int, float))
                    and type(count) is int
                    and rating.get("scale_max", 5) == 5
                    else None
                )
        elif kind == "color":
            # Exact structured labels only; compound names need human review.
            for record in [product, *variants]:
                for option in record.get("options", []):
                    if option.get("name", "").casefold() == "color":
                        labels = [option.get("label")] + [
                            v.get("label") for v in option.get("values", [])
                        ]
                        values.extend(
                            label.casefold() == "black"
                            for label in labels
                            if isinstance(label, str)
                        )
        elif kind == "model_3d":
            values = [m.get("type") == "model_3d" for m in product.get("media", [])]
        else:
            raise ValueError(f"Unknown filter {kind}")
        key = "matched" if any(v is True for v in values) else "not_matched"
        if not values or (key != "matched" and None in values):
            key = "unknown"
        outcomes[key] += 1
    status = "empty" if not products else "consistent"
    if outcomes["unknown"] or outcomes["not_matched"]:
        status = "needs_review"
    return {"status": status, "products_checked": len(products), "outcomes": dict(outcomes)}


def next_page_request(catalog: dict, data: dict) -> dict | None:
    page = data.get("pagination", {})
    cursor = page.get("cursor")
    if page.get("has_next_page") is not True or not isinstance(cursor, str) or not cursor:
        return None
    return {**catalog, "pagination": {**catalog["pagination"], "cursor": cursor}}


def image_source(products: list[dict]) -> tuple[dict, str] | None:
    # Use a public catalog product photo, never a shopper photo or arbitrary URL.
    for product in products:
        if not product.get("id"):
            continue
        for record in [product, *product.get("variants", [])]:
            for media in record.get("media", []):
                url = media.get("url", "")
                parts = urlsplit(url)
                if (
                    media.get("type") == "image"
                    and parts.scheme == "https"
                    and parts.hostname == "cdn.shopify.com"
                    and parts.port in (None, 443)
                    and not parts.username
                    and not parts.password
                ):
                    return product, url
    return None


def fetch_image(client: httpx.Client, url: str) -> tuple[str, bytes]:
    with client.stream("GET", url, follow_redirects=False) as response:
        if not response.is_success:
            raise ValueError(f"Image HTTP {response.status_code}; redirects are not followed")
        content_type = response.headers.get("content-type", "").split(";")[0].strip()
        if content_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise ValueError("Unsupported image content type")
        chunks, total = [], 0
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > MAX_IMAGE_BYTES:
                raise ValueError("Product photo exceeds 5 MiB limit")
            chunks.append(chunk)
        if not total:
            raise ValueError("Empty product photo")
    return content_type, b"".join(chunks)


class Probe:
    def __init__(self, client: httpx.Client, output: Path, interval: float = 1):
        self.client, self.output, self.interval = client, output, interval
        self.evidence = {
            "started_at": datetime.now(UTC).isoformat(),
            "status": "running",
            "profile": PROFILE,
            "call_limit": MAX_CALLS,
            "calls": [],
            "checks": {},
            "limitations": [
                "Functional integration sample, not a controlled performance benchmark.",
                "An empty or missing-field result does not verify a filter.",
                "Same-photo ID retrieval is not real-shopper photo accuracy.",
                "Schema presence is observed, not guaranteed; condition/options may be inferred.",
                "No merchant payloads, prices, image bytes or opaque cursors saved.",
            ],
        }

    def call(self, label: str, tool: str, catalog: dict | None = None) -> dict | None:
        calls = self.evidence["calls"]
        if len(calls) >= MAX_CALLS:
            raise ValueError("Exploration call limit reached")
        if calls:
            time.sleep(self.interval)
        arguments = {"meta": {"ucp-agent": {"profile": PROFILE}}}
        params = {"arguments": arguments}
        if tool != "tools/list":
            arguments["catalog"] = catalog
            params["name"] = tool
        request = {
            "jsonrpc": "2.0",
            "id": len(calls) + 1,
            "method": "tools/list" if tool == "tools/list" else "tools/call",
            "params": params,
        }
        row = {"label": label, "tool": tool, "status": "running"}
        calls.append(row)
        print(f"[{len(calls)}/{MAX_CALLS}] {label}", flush=True)
        started = time.perf_counter()
        try:
            response = self.client.post(ENDPOINT, json=request)
            row.update(http_status=response.status_code, response_bytes=len(response.content))
            response.raise_for_status()
            body = response.json()
            if not isinstance(body, dict) or "error" in body:
                raise ValueError("JSON-RPC error or malformed envelope")
            result = body.get("result")
            if not isinstance(result, dict) or result.get("isError"):
                raise ValueError("MCP tool error or missing result")
            data = result if tool == "tools/list" else result.get("structuredContent")
            if not isinstance(data, dict):
                raise ValueError("Missing structuredContent")
            if tool == "tools/list":
                if not isinstance(data.get("tools"), list):
                    raise ValueError("Missing tools list")
                row["tool_names"] = [t.get("name") for t in data["tools"]]
            else:
                if data.get("ucp", {}).get("status") not in (None, "success"):
                    raise ValueError("UCP status is not success")
                products = products_in(data)
                row.update(inventory(products))
                row["fields"] = field_profile(data)
                row["message_codes"] = [m.get("code") for m in data.get("messages", [])]
            row["status"] = "ok"
            return data
        except httpx.RequestError as exc:
            row.update(status="transport_error", error=f"{type(exc).__name__}: {exc}")
            raise
        except (ValueError, httpx.HTTPStatusError) as exc:
            row.update(status="response_error", error=str(exc))
            return None
        finally:
            row["elapsed_seconds"] = round(time.perf_counter() - started, 6)
            self.save()

    def search(self, label: str, query: str | None = None, **kwargs) -> dict | None:
        catalog = {"pagination": {"limit": 10}, **kwargs}
        if query is not None:
            catalog["query"] = query
        return self.call(label, "search_catalog", catalog)

    def run(self) -> None:
        if self.call("discover_tools", "tools/list") is None:
            raise ValueError("Tool discovery failed; inspect saved error before more calls")
        checks = self.evidence["checks"]
        mixer = self.search("exact_model", "KitchenAid K45SSWH")
        if mixer and products_in(mixer):
            candidates = [p for p in products_in(mixer) if p.get("id")][:3]
            ids = [p["id"] for p in candidates]
            for rank, product_id in enumerate(ids, 1):
                detail = self.call(f"detail_{rank}", "get_product", {"id": product_id})
                if detail:
                    found = products_in(detail)
                    checks[f"detail_{rank}"] = {
                        "requested_id_returned": any(p.get("id") == product_id for p in found),
                        "search": inventory([candidates[rank - 1]]),
                        "detail": inventory(found),
                    }
            if ids:
                lookup = self.call("lookup_three", "lookup_catalog", {"ids": ids})
                if lookup:
                    returned = {p.get("id") for p in products_in(lookup)}
                    checks["lookup"] = {"requested": len(ids), "resolved": len(set(ids) & returned)}

        shoes_query = {"query": "Nike Air Max", "pagination": {"limit": 10}}
        shoes = self.call("pagination_page_1", "search_catalog", shoes_query)
        if shoes is not None:
            next_request = next_page_request(shoes_query, shoes)
            checks["pagination"] = {"status": "no_usable_cursor"}
            if next_request:
                page2 = self.call("pagination_page_2", "search_catalog", next_request)
                if page2 is not None:
                    first = {p.get("id") for p in products_in(shoes)} - {None}
                    second = {p.get("id") for p in products_in(page2)} - {None}
                    checks["pagination"] = {
                        "status": "observed" if second - first else "needs_review",
                        "cursor_forwarded_unchanged": True,
                        "page_1_ids": len(first),
                        "page_2_ids": len(second),
                        "overlap": len(first & second),
                        "new_ids": len(second - first),
                    }

        filters = [
            ("price", "KitchenAid stand mixer", {"price": {"min": 5000, "max": 40000}}),
            (
                "rating",
                "KitchenAid stand mixer",
                {"rating": {"variant": {"min": 4, "min_count": 1}}},
            ),
            ("color", "Nike Air Max", {"attributes": [{"name": "Color", "values": ["Black"]}]}),
            ("model_3d", "armchair", {"media": [{"type": "model_3d"}]}),
        ]
        for kind, query, spec in filters:
            data = self.search(f"filter_{kind}", query, filters=spec, context={"currency": "USD"})
            if data is not None:
                check = filter_check(products_in(data), kind)
                check["message_codes"] = [m.get("code") for m in data.get("messages", [])]
                if check["message_codes"]:
                    check["status"] = "needs_review"
                checks[kind] = check

        drill = self.search("kit_model", "DEWALT DCD794D1")
        seeds = [
            ("mixer", "KitchenAid stand mixer", mixer),
            ("shoes", "Nike Air Max", shoes),
            ("drill", "DEWALT cordless drill", drill),
        ]
        for name, query, data in seeds:
            seed = image_source(products_in(data)) if data is not None else None
            if seed is None:
                checks[f"image_{name}"] = {"status": "no_supported_source_photo"}
                continue
            product, url = seed
            try:
                mime, photo = fetch_image(self.client, url)
            except ValueError as exc:
                checks[f"image_{name}"] = {"status": "photo_unavailable", "reason": str(exc)}
                continue
            like = [{"image": {"content_type": mime, "data": base64.b64encode(photo).decode()}}]
            for mode in ("image_only", "image_and_text"):
                label = f"{name}_{mode}"
                result = self.search(label, query if mode == "image_and_text" else None, like=like)
                if result is not None:
                    ids = [p.get("id") for p in products_in(result)]
                    rank = ids.index(product["id"]) + 1 if product.get("id") in ids else None
                    checks[label] = {
                        "status": "observed",
                        "returned": len(ids),
                        "source_product_rank": rank,
                        "same_product_top_10": rank is not None,
                        "image_bytes": len(photo),
                        "image_content_type": mime,
                        "human_visual_quality": "not_assessed",
                    }
        self.evidence["status"] = "run_finished_review_required"

    def save(self) -> None:
        self.output.mkdir(parents=True, exist_ok=True)
        (self.output / "results.json").write_text(
            json.dumps(self.evidence, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        lines = [
            "# Shopify capability evidence",
            "",
            f"Status: {self.evidence['status']}",
            "",
            "| Call | Outcome | HTTP | Seconds | Products |",
            "| --- | --- | --- | --- | --- |",
        ]
        for row in self.evidence["calls"]:
            lines.append(
                f"| {row['label']} | {row['status']} | {row.get('http_status', '')} | "
                f"{row.get('elapsed_seconds', '')} | {row.get('products', '')} |"
            )
        lines += [
            "",
            "## Checks",
            "",
            "```json",
            json.dumps(self.evidence["checks"], indent=2),
            "```",
            "",
            "## Limits",
            "",
        ]
        lines += [f"- {s}" for s in self.evidence["limitations"]]
        if self.evidence.get("error"):
            lines += ["", "Run error: " + self.evidence["error"]]
        (self.output / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    output = root / "data" / "partners" / f"capability-{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}"
    with httpx.Client(
        timeout=httpx.Timeout(30, connect=10),
        follow_redirects=False,
        headers={"Accept": "application/json", "User-Agent": "NACK-exploration/0.2"},
    ) as client:
        probe = Probe(client, output)
        try:
            probe.run()
        except (httpx.RequestError, ValueError) as exc:
            probe.evidence.update(status="blocked", error=f"{type(exc).__name__}: {exc}")
        finally:
            probe.save()
    print(f"Status: {probe.evidence['status']}\nSaved: {output / 'summary.md'}")
    print(f"Detailed field evidence: {output / 'results.json'}")
    if probe.evidence["status"] == "blocked":
        raise SystemExit(1)


if __name__ == "__main__":
    main()

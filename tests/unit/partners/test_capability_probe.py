"""Offline checks for the exploration harness; all catalog records are synthetic."""

import json
import runpy
from pathlib import Path

import httpx
import pytest

PROBE = runpy.run_path(
    str(Path(__file__).resolve().parents[3] / "reports/partners/shopify_capability_probe.py")
)


def product(number=1):
    return {
        "id": f"fixture-product-{number}",
        "title": "Synthetic fixture, never a merchant listing",
        "media": [{"type": "image", "url": "https://cdn.shopify.com/fixture.jpg"}],
        "options": [{"name": "Color", "values": [{"label": "Black"}]}],
        "variants": [
            {
                "id": f"fixture-variant-{number}",
                "seller": {"id": f"fixture-shop-{number}"},
                "price": {"amount": 20000, "currency": "USD"},
                "rating": {"value": 4.5, "count": 10},
                "condition": ["new"],
            }
        ],
    }


def test_presence_uses_parent_denominator_and_records_nulls():
    rows = PROBE["field_profile"]({"products": [{"rating": None}, {}]})
    assert rows["$.products[].rating"] == {
        "present": 1,
        "nulls": 1,
        "types": {"NoneType": 1},
        "parent_occurrences": 2,
    }
    assert rows["$.products[]"]["present"] == 2


@pytest.mark.parametrize("kind", ["price", "rating", "color", "model_3d"])
def test_empty_results_never_verify_a_filter(kind):
    assert PROBE["filter_check"]([], kind)["status"] == "empty"


def test_price_keeps_currency_and_does_not_use_product_price_range():
    item = product()
    item["price_range"] = {"min": {"amount": 10000, "currency": "USD"}}
    item["variants"][0]["price"]["currency"] = "JPY"
    assert PROBE["filter_check"]([item], "price")["outcomes"] == {"unknown": 1}
    item["variants"][0]["price"] = {"amount": 60000, "currency": "USD"}
    assert PROBE["filter_check"]([item], "price")["status"] == "needs_review"


def test_rating_requires_offer_rating_and_at_least_one_qualifying_offer():
    item = product()
    item["rating"] = {"value": 5, "count": 500}
    item["variants"][0].pop("rating")
    assert PROBE["filter_check"]([item], "rating")["status"] == "needs_review"
    item["variants"] += [{"rating": {"value": 4.5, "count": 2}}]
    assert PROBE["filter_check"]([item], "rating")["status"] == "consistent"
    item["variants"][-1]["rating"]["count"] = 0
    assert PROBE["filter_check"]([item], "rating")["status"] == "needs_review"


def test_color_title_is_not_a_structured_color_and_3d_needs_actual_media():
    item = product()
    item.pop("options")
    item["title"] = "Black 3D chair"
    assert PROBE["filter_check"]([item], "color")["status"] == "needs_review"
    assert PROBE["filter_check"]([item], "model_3d")["status"] == "needs_review"
    item["media"].append({"type": "model_3d", "url": "https://cdn.shopify.com/fixture.glb"})
    assert PROBE["filter_check"]([item], "model_3d")["status"] == "consistent"


def test_cursor_is_opaque_and_original_request_is_unchanged():
    original = {"query": "sample", "pagination": {"limit": 10}, "filters": {"available": True}}
    cursor = "opaque /+=?&value"
    request = PROBE["next_page_request"](
        original, {"pagination": {"has_next_page": True, "cursor": cursor}}
    )
    assert request["pagination"] == {"limit": 10, "cursor": cursor}
    assert request["filters"] == original["filters"]
    assert original["pagination"] == {"limit": 10}
    assert PROBE["next_page_request"](original, {"pagination": {"has_next_page": True}}) is None


@pytest.mark.parametrize(
    "url",
    [
        "https://cdn.shopify.com.attacker.example/image.jpg",
        "http://cdn.shopify.com/image.jpg",
        "https://user@cdn.shopify.com/image.jpg",
        "https://127.0.0.1/image.jpg",
    ],
)
def test_image_source_rejects_nonpublic_or_noncatalog_hosts(url):
    item = product()
    item["media"][0]["url"] = url
    assert PROBE["image_source"]([item]) is None


def test_image_download_does_not_follow_redirects():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(302, headers={"location": "https://elsewhere.example/private"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(ValueError, match="redirects"):
            PROBE["fetch_image"](client, "https://cdn.shopify.com/fixture.jpg")
    assert len(requests) == 1


def test_missing_product_identity_cannot_be_an_image_recovery_target():
    item = product()
    item.pop("id")
    assert PROBE["image_source"]([item]) is None


def test_transport_failure_is_saved_and_never_counted_as_a_success(tmp_path):
    def handler(request):
        raise httpx.ConnectError("synthetic DNS failure", request=request)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        probe = PROBE["Probe"](client, tmp_path, interval=0)
        with pytest.raises(httpx.ConnectError):
            probe.run()
    result = json.loads((tmp_path / "results.json").read_text())
    assert len(result["calls"]) == 1
    assert result["calls"][0]["status"] == "transport_error"
    assert not result["checks"]


@pytest.mark.parametrize(
    "body",
    [
        {"error": {"code": -32602}},
        {"result": {"isError": True}},
        {"result": {"structuredContent": {"ucp": {"status": "error"}, "products": []}}},
        {"result": {"structuredContent": {"products": "not a list"}}},
    ],
)
def test_http_200_is_not_enough_for_catalog_success(tmp_path, body):
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body))) as c:
        probe = PROBE["Probe"](c, tmp_path, interval=0)
        assert probe.search("bad", "sample") is None
    assert probe.evidence["calls"][0]["status"] == "response_error"


def test_complete_mock_run_checks_images_pagination_and_saves_no_listing_payload(tmp_path):
    requests = []

    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"fixture")
        body = json.loads(request.content)
        requests.append(body)
        if body["method"] == "tools/list":
            return httpx.Response(200, json={"result": {"tools": [{"name": "search_catalog"}]}})
        catalog = body["params"]["arguments"]["catalog"]
        if body["params"]["name"] == "get_product":
            item = product(int(catalog["id"].rsplit("-", 1)[-1]))
            data = {"product": item}
        else:
            numbers = [4, 5] if "cursor" in catalog.get("pagination", {}) else [1, 2, 3]
            items = [product(n) for n in numbers]
            if "media" in catalog.get("filters", {}):
                for item in items:
                    item["media"].append({"type": "model_3d"})
            data = {"products": items, "pagination": {"has_next_page": True, "cursor": "opaque?=="}}
        return httpx.Response(200, json={"result": {"structuredContent": data}})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        probe = PROBE["Probe"](client, tmp_path, interval=0)
        probe.run()
        probe.save()
    assert len(requests) == 19 <= PROBE["MAX_CALLS"]
    checks = probe.evidence["checks"]
    assert checks["pagination"]["new_ids"] == 2
    assert checks["lookup"] == {"requested": 3, "resolved": 3}
    for kind in ("price", "rating", "color", "model_3d"):
        assert checks[kind]["status"] == "consistent"
    assert len([r for r in checks if r.endswith(("image_only", "image_and_text"))]) == 6
    saved = (tmp_path / "results.json").read_text()
    assert "fixture-product" not in saved
    assert "Synthetic fixture" not in saved
    assert "opaque?==" not in saved
    assert "Zml4dHVyZQ==" not in saved
    serialized = json.dumps(requests)
    for field in ("address_country", "postal_code", "buyer_ip", "ships_to", "checkout"):
        assert field not in serialized

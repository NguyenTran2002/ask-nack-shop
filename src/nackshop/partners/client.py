"""Shopify's Global Catalog over MCP (Prices & Partners seat; ARCHITECTURE.md 7.4)."""

import base64
import io
import json
import uuid
from contextlib import nullcontext
from decimal import ROUND_FLOOR, Decimal
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from nackshop.contracts.partners import PartnerProduct
from nackshop.partners.normalize import normalize_product, web_url

ENDPOINT = "https://catalog.shopify.com/api/ucp/mcp"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
HTTP_TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class CatalogError(RuntimeError):
    """A failed catalog request, distinct from a successful empty search or missing product."""


def _image_content(image: bytes) -> dict[str, str]:
    if not isinstance(image, bytes) or not 0 < len(image) <= MAX_IMAGE_BYTES:
        raise ValueError("image must contain at most 5 MiB of encoded image bytes")
    try:
        with Image.open(io.BytesIO(image)) as original:
            if (
                original.format not in {"JPEG", "PNG", "WEBP"}
                or original.width * original.height > 16_000_000
            ):
                raise ValueError("unsupported image format or image exceeds 16 million pixels")
            upright = ImageOps.exif_transpose(original)
            upright.thumbnail((1024, 1024))
            # A fresh canvas deliberately excludes EXIF/GPS and other embedded metadata.
            clean = Image.new("RGB", upright.size, "white")
            rgba = upright.convert("RGBA")
            clean.paste(rgba, mask=rgba.getchannel("A"))
            output = io.BytesIO()
            clean.save(output, format="JPEG", quality=90)
    except (OSError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        raise ValueError("image could not be decoded") from exc
    return {
        "content_type": "image/jpeg",
        "data": base64.b64encode(output.getvalue()).decode("ascii"),
    }


def _unique_object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


class ShopifyCatalogClient:
    """The `PartnerCatalog` contract over Shopify's catalog MCP endpoint: every request carries
    our agent profile (`profile_url`); results come back as `PartnerProduct`s, never raw MCP
    JSON. No buyer IP or location is ever sent.

    Each search/get makes at most one catalog request: no automatic pagination, detail fan-out,
    redirects, retries, or persistent caching. The caller budgets calls and the whole-run timeout.
    Injected HTTP clients stay caller-owned. Tests use synthetic MockTransport responses only.
    """

    def __init__(self, profile_url: str, http: httpx.Client | None = None):
        if not web_url(profile_url, https_only=True) or urlsplit(profile_url).fragment:
            raise ValueError("profile_url must be an HTTPS URL without credentials or a fragment")
        profile = urlsplit(profile_url)
        if profile.hostname == "shopify.dev" and profile.path.startswith(
            "/ucp/agent-profiles/examples/"
        ):
            raise ValueError(
                "Shopify's example profile is for exploration only; supply our hosted profile"
            )
        self.profile_url, self.http = profile_url, http

    def _call(self, tool: str, catalog: dict) -> dict:
        request_id = uuid.uuid4().hex
        request = {
            "jsonrpc": "2.0",
            "id": request_id,
            "method": "tools/call",
            "params": {
                "name": tool,
                "arguments": {
                    "meta": {"ucp-agent": {"profile": self.profile_url}},
                    "catalog": catalog,
                },
            },
        }
        try:
            # Creating our own client per request avoids an unclosed process-wide pool in the
            # existing build_services lifecycle. Injection permits a caller-managed reusable pool.
            with nullcontext(self.http) if self.http is not None else httpx.Client() as client:
                with client.stream(
                    "POST",
                    ENDPOINT,
                    json=request,
                    follow_redirects=False,
                    timeout=HTTP_TIMEOUT,
                    headers={"Accept": "application/json", "User-Agent": "NACK-Shop/0.1"},
                ) as response:
                    response.raise_for_status()
                    body = bytearray()
                    for chunk in response.iter_bytes(chunk_size=64 * 1024):
                        if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                            raise CatalogError("Catalog response exceeds the size limit")
                        body.extend(chunk)
            envelope = json.loads(body, object_pairs_hook=_unique_object)
        except (httpx.HTTPError, ValueError, ImportError) as exc:
            raise CatalogError("Catalog request failed or returned invalid JSON") from exc
        if (
            not isinstance(envelope, dict)
            or envelope.get("jsonrpc") != "2.0"
            or envelope.get("id") != request_id
            or "error" in envelope
        ):
            raise CatalogError("Invalid catalog JSON-RPC envelope")
        result = envelope.get("result")
        if not isinstance(result, dict) or result.get("isError"):
            raise CatalogError("Catalog tool returned an error")
        data = result.get("structuredContent")
        if not isinstance(data, dict):
            raise CatalogError("Catalog tool did not return structured content")
        ucp = data.get("ucp", {})
        if not isinstance(ucp, dict) or ucp.get("status") not in (None, "success"):
            raise CatalogError("Catalog UCP status is not success")
        return data

    def search(
        self,
        query: str,
        *,
        image: bytes | None = None,
        price_max: float | None = None,
        limit: int = 20,
    ) -> list[PartnerProduct]:
        """Search one page. price_max is in USD major units; only native USD can pass it.

        For a budget that includes FX-normalized offers, search without price_max and apply
        the ceiling in the caller after prepare_partner_listings. No location is supplied.
        """
        if type(limit) is not int or not 0 <= limit <= 50:
            raise ValueError("limit must be an integer from 0 to 50")
        if not isinstance(query, str):
            raise ValueError("query must be text")
        ceiling = None
        if price_max is not None:
            if isinstance(price_max, bool) or not isinstance(price_max, (float, int)):
                raise ValueError("price_max must be a finite positive USD amount")
            ceiling = Decimal(str(price_max))
            if not ceiling.is_finite() or ceiling <= 0:
                raise ValueError("price_max must be a finite positive USD amount")
        if limit == 0:
            return []
        if not query.strip() and image is None:
            raise ValueError("a nonempty query or image is required")
        catalog = {"pagination": {"limit": limit}, "sources": ["shopify", "external"]}
        if query.strip():
            catalog["query"] = query
        if image is not None:
            catalog["like"] = [{"image": _image_content(image)}]
        if ceiling is not None:
            catalog["context"] = {"currency": "USD"}
            catalog["filters"] = {
                "price": {"max": int((ceiling * 100).to_integral_value(rounding=ROUND_FLOOR))}
            }
        data = self._call("search_catalog", catalog)
        if not isinstance(data.get("products"), list):
            raise CatalogError("Catalog search did not return a product list")
        by_id, conflicts = {}, set()
        for raw in data["products"]:
            product = normalize_product(raw, price_max=ceiling)
            if product is not None:
                previous = by_id.get(product.partner_id)
                if previous is not None and previous != product:
                    conflicts.add(product.partner_id)
                by_id.setdefault(product.partner_id, product)
        return [p for key, p in by_id.items() if key not in conflicts][:limit]

    def get(self, partner_id: str) -> PartnerProduct | None:
        if not isinstance(partner_id, str) or not partner_id.strip() or len(partner_id) > 200:
            raise ValueError("partner_id must contain 1 to 200 characters")
        data = self._call("get_product", {"id": partner_id})
        if "product" not in data:
            messages = data.get("messages", [])
            if isinstance(messages, list) and any(
                isinstance(message, dict) and message.get("code") == "not_found"
                for message in messages
            ):
                return None
            raise CatalogError("Catalog detail did not return a product")
        raw = data["product"]
        if raw is None:
            return None
        if not isinstance(raw, dict) or raw.get("id") != partner_id:
            raise CatalogError("Catalog detail returned a different product ID")
        return normalize_product(raw)

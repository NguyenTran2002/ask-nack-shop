"""Shopify's Global Catalog over MCP (Prices & Partners seat; ARCHITECTURE.md 7.4)."""

import base64
import io
import json
import logging
import math
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import ROUND_FLOOR, Decimal
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

import httpx
from PIL import Image, ImageOps, UnidentifiedImageError

from nackshop.contracts.partners import PartnerProduct
from nackshop.partners.normalize import normalize_product, web_url

ENDPOINT = "https://catalog.shopify.com/api/ucp/mcp"
MAX_RESPONSE_BYTES = 8 * 1024 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
HTTP_TIMEOUT = httpx.Timeout(10.0, connect=5.0)
CALL_TIMEOUT_S = 15.0  # one search or get in all, retries and waits included (F33's tool cap)
MAX_ATTEMPTS = 3  # a request answered 429 is repeated at most twice
BACKOFF_BASE_S = 1.0  # the wait after the first 429 without a Retry-After; doubles, capped
BACKOFF_MAX_S = 4.0
MIN_ATTEMPT_S = 1.0  # a retry starts only if at least this much of the deadline would remain

log = logging.getLogger(__name__)
_clock = time.monotonic  # tests replace both, so no test really waits
_sleep = time.sleep


class CatalogError(RuntimeError):
    """A failed catalog request, distinct from a successful empty search or missing product."""


def _retry_delay(response: httpx.Response, attempt: int) -> float:
    """Seconds to wait before repeating a request answered 429: the server's `Retry-After`
    (delta-seconds or an HTTP date) when it is usable, else 1 s, 2 s, 4 s... capped."""
    value = response.headers.get("retry-after", "").strip()
    if value:
        try:
            seconds = float(value)
        except ValueError:
            try:
                when = parsedate_to_datetime(value)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=UTC)
                seconds = (when - datetime.now(UTC)).total_seconds()
            except (TypeError, ValueError, IndexError):
                seconds = math.nan
        if math.isfinite(seconds):
            return max(0.0, seconds)
    return min(BACKOFF_MAX_S, BACKOFF_BASE_S * 2 ** (attempt - 1))


def _detail(exc: CatalogError) -> str:
    """The error type (and HTTP status) behind a CatalogError; never a URL or a message that
    could carry one, since httpx's own messages name the request URL."""
    cause = exc.__cause__
    if cause is None:
        return "no cause"
    if isinstance(cause, httpx.HTTPStatusError):
        return f"{type(cause).__name__}, HTTP {cause.response.status_code}"
    return type(cause).__name__


@contextmanager
def _logged(operation: str):
    try:
        yield
    except CatalogError as exc:
        log.warning("partner catalog %s failed: %s (%s)", operation, exc, _detail(exc))
        raise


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

    Each search/get makes one catalog request: no automatic pagination, detail fan-out,
    redirects, or persistent caching. The only retry is for HTTP 429 (Shopify asks callers to be
    polite): it waits for `Retry-After`, else 1 s, 2 s, capped at 4 s, and repeats at most twice.
    A wait that would leave under `MIN_ATTEMPT_S` of the call's `call_timeout_s` fails the call
    instead, and every attempt is itself cut off at that deadline (`_attempt`), so a call, its
    retries and its whole body read take at most `call_timeout_s` of wall time. An attempt cut off
    leaves its worker thread to finish alone, and a 429 retry after the caller gave up can still
    send a request, so one counted call can cost up to 3 requests. The caller still budgets calls
    and the whole-run timeout.
    One `httpx.Client` serves every call (created on first use; `close()` releases it; nothing in
    `build_services` calls it, so a service's client lives until the process exits). An
    injected HTTP client stays caller-owned. Tests use synthetic MockTransport responses only.
    """

    def __init__(
        self,
        profile_url: str,
        http: httpx.Client | None = None,
        *,
        call_timeout_s: float = CALL_TIMEOUT_S,
    ):
        if not math.isfinite(call_timeout_s) or call_timeout_s <= 0:
            raise ValueError("call_timeout_s must be positive and finite")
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
        self.call_timeout_s = call_timeout_s
        self._owned: httpx.Client | None = None  # ours, made on first use
        self._lock = threading.Lock()

    def close(self) -> None:
        """Release the client this object made; an injected one is left to its owner."""
        with self._lock:
            owned, self._owned = self._owned, None
        if owned is not None:
            owned.close()

    def __enter__(self) -> "ShopifyCatalogClient":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    def _client(self) -> httpx.Client:
        if self.http is not None:
            return self.http
        with self._lock:
            if self._owned is None:
                self._owned = httpx.Client()
            return self._owned

    def _attempt(self, request: dict, deadline: float) -> bytes:
        """One attempt, run so that it cannot outlast `deadline`.

        httpx times connect, headers and every body read separately, each from its own start, so
        no httpx setting makes the sum a hard bound (one attempt could run 25 s or more past a
        15 s deadline). Rather than recompute a timeout before every operation, which the
        transport does not let us do between a header read and a chunk, the attempt runs on a
        worker that is waited for at most the time left: the project's own bounded-call helper
        (`run_bounded`, as the partner subagent uses it). A worker past the deadline is
        abandoned (threads cannot be killed); its httpx timeouts and its own deadline check end
        it soon after, and the retry loop never waits for it.
        """
        # Imported at call time: agent.tools -> agent.services -> this module.
        from nackshop.agent.tools import JobTimedOut, run_bounded

        left = deadline - _clock()
        if left <= 0:
            raise CatalogError("Catalog request ran out of time")
        try:
            return run_bounded(lambda: self._post(request, deadline), left, name="partner-http")
        except JobTimedOut as exc:
            raise CatalogError("Catalog request ran out of time") from exc

    def _post(self, request: dict, deadline: float) -> bytes:
        """One request's body, on the worker. Each httpx operation also gets at most what is left
        (and at most HTTP_TIMEOUT), so an abandoned worker ends soon after the deadline."""
        left = deadline - _clock()
        if left <= 0:
            raise CatalogError("Catalog request ran out of time")
        timeout = httpx.Timeout(
            min(HTTP_TIMEOUT.read, left), connect=min(HTTP_TIMEOUT.connect, left)
        )
        with self._client().stream(
            "POST",
            ENDPOINT,
            json=request,
            follow_redirects=False,
            timeout=timeout,
            headers={"Accept": "application/json", "User-Agent": "NACK-Shop/0.1"},
        ) as response:
            response.raise_for_status()
            body = bytearray()
            for chunk in response.iter_bytes(chunk_size=64 * 1024):
                if _clock() > deadline:
                    raise CatalogError("Catalog request ran out of time")
                if len(body) + len(chunk) > MAX_RESPONSE_BYTES:
                    raise CatalogError("Catalog response exceeds the size limit")
                body.extend(chunk)
        return bytes(body)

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
        deadline = _clock() + self.call_timeout_s
        attempt = 0
        while True:
            attempt += 1
            try:
                body = self._attempt(request, deadline)
                break
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code == 429 and attempt < MAX_ATTEMPTS:
                    delay = _retry_delay(exc.response, attempt)
                    if deadline - _clock() - delay >= MIN_ATTEMPT_S:
                        _sleep(delay)
                        continue
                raise CatalogError("Catalog request failed or returned invalid JSON") from exc
            except (httpx.HTTPError, ValueError, ImportError) as exc:
                raise CatalogError("Catalog request failed or returned invalid JSON") from exc
        try:
            envelope = json.loads(body, object_pairs_hook=_unique_object)
        except ValueError as exc:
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
        with _logged("search"):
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
        with _logged("get"):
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

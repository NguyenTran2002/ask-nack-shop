"""The partner merchants subagent: its loop and its report (Prices & Partners seat;
ARCHITECTURE.md 7.4).

What the model reads (F82): each search's tool result names its top `SHOWN_PER_SEARCH` hits (ID
and title) and how many came back; each step's snapshot carries only the latest step's searches as
compact rows (ID, title, price, currency, merchant count, condition) and the products the model
read with `get_product`, with their attributes and offers (offer rows are shared out with a floor
per read, the newest reads first). Everything a search returned is still remembered, so an ID from
an earlier result stays valid for selection, but the accumulated pile is never re-sent.

How a run ends (F83, F85): the model's final JSON selects the listings the report keeps. A final
reply that can't be used (or no final reply) gets one repair turn asking for only the JSON; if
that fails too, the report keeps the products the model read in detail, and if it read none, no
listings, with a note that the search couldn't finish. Unrelated search hits never reach the
shopper as a fallback.

The model's sentence (F91): when the filter refuses the final reply's text, one text repair names
the refused words and asks for the sentence again; it is a model step under `max_steps`, inside
the run's time bound. If the rewrite fails too, the fixed sentence stands."""

import json
import logging
import re
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from openai import APIError
from pydantic import ValidationError

from nackshop.contracts.llm import ChatClient
from nackshop.contracts.partners import (
    MAX_PARTNER_LISTINGS,
    PartnerCatalog,
    PartnerLimits,
    PartnerProduct,
    PartnerReport,
)
from nackshop.contracts.pricing import JudgedListing, Listing
from nackshop.partners.client import CatalogError
from nackshop.partners.fx import FrankfurterClient
from nackshop.partners.pricing import prepare_partner_listings
from nackshop.partners.prompts import (
    FINAL_REPLY_REMINDER,
    PARTNER_PROMPT,
    SHOWN_PER_SEARCH,
    repair_text,
    text_repair_text,
    tool_specs,
)
from nackshop.partners.reporting import (
    FALLBACK_TEXT,
    Comparison,
    qualitative_text,
    refused_words,
)
from nackshop.pricing.judge import run_judge
from nackshop.pricing.stats import compute_price_stats

log = logging.getLogger(__name__)
_clock = time.monotonic
_FX_CLIENT = FrankfurterClient()  # Lazy, thread-safe reference-rate cache; no import-time HTTP.
# Report bounds (F42): five runs at both bounds plus a full cart stay inside the signed state's
# 1 MiB (F33's 5 runs, F36's `max_state_bytes`) with mostly-ASCII text, with room to spare, and
# still fit with 3-byte (CJK) text; the text bound counts characters, the state limit bytes, so
# 4-byte text could pass it (then `partner_limit`). At 128 KB and 24k characters, five worst-case
# reports with a full cart signed to about 1.04 MB. A typical report is far below either bound.
# Since F82 the record bound applies to the report's selected records (and to any one record),
# not to everything the run remembers.
_MAX_RECORD_BYTES = 96_000
_MAX_REPORT_CHARS = 16_000
# F82: each search shows its top `SHOWN_PER_SEARCH` hits; the run remembers every hit (at most
# `_MAX_REMEMBERED` product groups, a memory bound far above a run's real use).
_MAX_REMEMBERED = 500
# F82: each detail read gets at least this many offer rows in a snapshot, newest reads first; the
# rows left go to the newest reads, so the product just read is complete when the bound allows.
_OFFER_FLOOR = 5
_MAX_COMPACT_TITLE = 300
# F83: the fallback notes. The first replaces the model's selection with what it read in detail;
# the second says honestly that no listing is shown.
FALLBACK_DETAIL_NOTE = (
    "The search ended without a usable final selection, so only the listings it read in detail "
    "are shown."
)
FALLBACK_NONE_NOTE = "The partner search couldn't finish, so no listings are shown."
INVALID_FINAL_NOTE = "The model's final report could not be validated."
INCOMPLETE_NOTE = "The model did not return a complete usable response."
NO_REPORT_NOTE = "The model did not write its report after the search limit."
# Dropped from the report once a repair turn brought a usable final reply.
_REPAIRED_NOTES = (INVALID_FINAL_NOTE, INCOMPLETE_NOTE, NO_REPORT_NOTE)
FINAL_KEYS = ("query_understood", "text", "partner_ids")
# A number followed by one of these is a quantity or size ("1 TB", "42 piece"), not a house
# number. Only multi-letter units and counts that don't double as street names or letters: never
# "W", "K", "M", "Bay", "Port", "Car", "Seat" ("100 W Madison Street", "12 Bay Road").
_QUANTITY_WORDS = (
    "kb|mb|gb|tb|mm|cm|in|inch|inches|ft|feet|yd|yds|oz|lb|lbs|kg|ml|liter|liters|litre|litres|"
    "gallon|gallons|gal|qt|quart|quarts|pack|packs|pk|piece|pieces|pc|pcs|count|ct|set|sets|"
    "player|players|person|people|volt|volts|watt|watts|mah|hz|amp|amps|channel|channels"
)
# "drive" after one of these is a device or a drivetrain ("hard drive", "4 wheel drive").
_DEVICE_DRIVE = "".join(
    rf"(?<!{word}\s)"
    for word in ("hard", "flash", "disk", "disc", "thumb", "pen", "usb", "ssd", "wheel", "optical")
    + ("tape", "zip", "external", "portable", "state", "network", "floppy")
)
# A street word followed by one of these names a toy or a product ("10 car track lane set").
_PRODUCT_AFTER = (
    r"(?!\s+(?:sets?|tracks?|race|racer|racing|playsets?|bikes?|maps?|signs?|kits?|toys?|games?|"
    r"pieces?|tiles?|mats?|trucks?|cars?|rc)\b)"
)
# US street types that rarely name a product, spelled out and abbreviated ("742 Evergreen
# Terrace", "12 Main St"). Not court, place, way, circle, square, trail or plaza, nor their
# abbreviations ("hard court", "Milky Way", "8 x 8 square", "180 ct"), and not "Dr" ("Solo 4 by
# Dr. Dre"): "drive" is spelled out, apart from devices (`_DEVICE_DRIVE`).
_STREET_WORDS = (
    "street|st|avenue|ave|road|rd|lane|ln|boulevard|blvd|terrace|ter|parkway|pkwy|highway|hwy"
)
# The address shape: a house number, one to three words (none a bare number, the first no unit),
# then the street type ending the phrase. A number earlier in the query never reaches it
# ("fish oil 1000 mg 180 ct", "Hot Wheels 1 64 highway patrol").
_ADDRESS = (
    rf"\b\d+\s+(?!(?:{_QUANTITY_WORDS})\b)(?:(?!\d+\b)\w[\w.'-]*\s+){{1,3}}"
    rf"(?:{_STREET_WORDS}|{_DEVICE_DRIVE}drive)\b{_PRODUCT_AFTER}"
)
_PRIVATE_QUERY = re.compile(
    r"@|https?://|\b(?:\d{1,3}\.){3}\d{1,3}\b|"
    r"\b(?:ship(?:ping)?\s+to|deliver(?:y)?\s+to|near\s+me|postal|zip\s*code|my\s+address)\b|"
    rf"{_ADDRESS}|"
    r"\+\d[\d ()-]{7,}|\b\d{3}[-.) ]\s*\d{3}[-. ]\d{4}\b",
    re.I,
)
_JUDGE_FAILED = object()  # the default judge call gave no usable answer
COULD_NOT_COMPARE_NOTE = (
    "Couldn't compare prices right now: the comparables check did not finish; "
    "no comparison numbers were computed."
)


class _RunExpired(Exception):
    pass


def _bounded(fn: Callable, deadline: float, name: str):
    # The public platform helper is imported at call time to avoid services -> subagent ->
    # tools -> services import cycles. It bounds waiting, not cancellation of an in-flight call.
    from nackshop.agent.tools import JobTimedOut, run_bounded

    remaining = deadline - _clock()
    if remaining <= 0:
        raise _RunExpired
    try:
        result = run_bounded(fn, remaining, name=name)
    except JobTimedOut as exc:
        raise _RunExpired from exc
    if _clock() >= deadline:
        raise _RunExpired
    return result


def _object(pairs: list[tuple]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _json_object(content: str, max_chars: int) -> dict:
    if not isinstance(content, str) or len(content) > max_chars:
        raise ValueError("invalid JSON text")
    value = json.loads(content, object_pairs_hook=_object)
    if not isinstance(value, dict):
        raise ValueError("JSON must be an object")
    return value


def _final_object(content: str, max_chars: int) -> dict:
    """The final reply's JSON object: the whole reply, or exactly one JSON object with text before
    or after it (prose, a code fence), which is discarded. A second object anywhere, a duplicate
    key, an invalid object, an unclosed "{" before the object or an unmatched "}" after it (a
    wrapper around it) or anything but an object refuses the reply. Balanced braces that hold no
    valid JSON, such as "{not JSON}", count as prose. Only braces are counted, so square brackets
    around the object ("[{...}]") are discarded like prose; both outcomes are harmless."""
    try:
        return _json_object(content, max_chars)
    except json.JSONDecodeError:
        pass
    body, decoder, found = content.strip(), json.JSONDecoder(object_pairs_hook=_object), []
    index = body.find("{")
    while index >= 0:
        try:
            value, end = decoder.raw_decode(body, index)
        except json.JSONDecodeError:
            index = body.find("{", index + 1)
            continue
        found.append((value, index, end))  # a raw decode from "{" is always an object
        index = body.find("{", end)
    if len(found) != 1:
        raise ValueError("the final reply must hold exactly one JSON object")
    value, start, end = found[0]
    before, after = body[:start], body[end:]
    if before.count("{") > before.count("}") or after.count("}") > after.count("{"):
        raise ValueError("an unclosed object encloses the final JSON object")
    return value


def parse_final_reply(content: str) -> dict:
    """The final reply's fields, checked as `final_draft` accepts them, before any filtering:
    `{"query_understood", "text", "partner_ids"}`, as the whole reply or with text around it.
    All three are required; any other key is ignored (F83)."""
    data = _final_object(content, 16_000)
    missing = [key for key in FINAL_KEYS if key not in data]
    if missing:
        raise ValueError("the final report has no " + " or ".join(missing))
    understood, prose = data["query_understood"], data["text"]
    if not isinstance(understood, str) or not understood.strip() or len(understood) > 1000:
        raise ValueError("invalid query_understood")
    if not isinstance(prose, str):
        raise ValueError("invalid report text")
    return {
        "query_understood": understood,
        "text": prose,
        "partner_ids": _unique_ids(data["partner_ids"], MAX_PARTNER_LISTINGS),
    }


def _unique_ids(values: object, maximum: int) -> list[str]:
    if not isinstance(values, list) or any(
        not isinstance(value, str) or not value.strip() or len(value) > 200 for value in values
    ):
        raise ValueError("invalid partner IDs")
    unique = list(dict.fromkeys(values))
    if len(unique) > maximum:
        raise ValueError("too many partner IDs")
    return unique


@dataclass(frozen=True)
class _Search:
    """One search the model ran: its query, whether it sent the photo, how many product groups
    came back, and the IDs of the top `SHOWN_PER_SEARCH` it was shown."""

    query: str
    use_image: bool
    returned: int
    shown: tuple[str, ...]


class _Run:
    def __init__(self, history, question, image, llm, catalog, limits, model, judge):
        self.question, self.image, self.llm, self.catalog = question, image, llm, catalog
        self.limits, self.model, self.judge = limits, model, judge
        self.deadline = _clock() + limits.timeout_s
        self.steps = self.catalog_calls = 0
        # The last step `max_steps` allows is the wrap-up, which offers no tools, so a run that
        # reaches a limit still ends with the model's report; tool steps and judge calls share
        # the rest (a one-step run has no wrap-up). A repair turn (F85) may follow it.
        self.tool_steps = limits.max_steps - 1 if limits.max_steps > 1 else 1
        self.records: dict[str, PartnerProduct] = {}  # everything the run remembers
        self.shown: set[str] = set()  # the IDs the model was shown, with their titles
        self.titles: set[str] = set()  # every title shown to the model in this run
        self.detailed: dict[str, None] = {}  # read with get_product, in reading order
        self.latest: list[_Search] = []  # the latest tool step's searches
        self.step_searches: list[_Search] | None = None
        self.comparisons: list[Comparison] = []
        self.notes: list[str] = []
        self.transcript: list[dict] = []
        self.call_ids: set[str] = set()
        self.understood = question.strip()[:1000] or "Products resembling the supplied photo"
        self.prose = FALLBACK_TEXT
        self.final_reply: str | None = None  # the final reply the selection came from
        self.refused: list[str] = []  # the words that made the filter refuse its text (F91)
        self.selected: list[str] | None = None
        self.chose_none = False  # the final reply's partner_ids was an empty list
        self.unusable: tuple[str | None, str] | None = None  # the reply to repair, and why
        self.repaired = False
        # Historical roles are data, never trusted system/developer instructions for this run.
        conversation = [
            {"role": item.get("role"), "content": item.get("content", "")}
            for item in history
            if isinstance(item, dict)
        ]
        self.base = [
            {"role": "system", "content": PARTNER_PROMPT},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "conversation": conversation,
                        "question": question,
                        "photo_available": image is not None,
                    },
                    ensure_ascii=False,
                ),
            },
        ]

    def note(self, text: str):
        if text not in self.notes:
            self.notes.append(text)

    def show(self, product: PartnerProduct):
        """Marks a product as shown to the model: its ID becomes selectable and its title a
        source of the numbers the model's text may copy (F49, F88)."""
        self.shown.add(product.partner_id)
        self.titles.add(product.title[:1000])

    def full_view(self, product: PartnerProduct, offers_left: int) -> dict:
        """A product read in detail, as the snapshot shows it: offers up to `offers_left`, and
        the attributes of the offers shown (at most 40)."""
        shown = product.offers[: max(0, offers_left)]
        attributes = {}
        for key, value in product.attributes.items():
            match = re.match(r"(?:inferred:)?offer:(\d+):", key)
            if match and int(match[1]) >= len(shown):
                continue
            attributes[key[:100]] = value[:500]
            if len(attributes) >= 40:
                break
        return {
            "partner_id": product.partner_id,
            "title": product.title[:1000],
            "source": product.source,
            "attributes": attributes,
            "offers": [
                {
                    "offer_index": index,
                    "merchant": offer.merchant[:200],
                    "price": offer.price,
                    "currency": offer.currency,
                    "condition": offer.condition,
                    "inferred_fields": offer.inferred_fields,
                }
                for index, offer in enumerate(shown)
            ],
            "offers_not_shown": len(product.offers) - len(shown),
        }

    def compact_view(self, product: PartnerProduct) -> dict:
        """A search hit as the snapshot shows it (F82): ID, title, the lowest price in its most
        common currency, how many merchants offer it, and the offers' conditions."""
        currencies = Counter(offer.currency for offer in product.offers)
        currency = currencies.most_common(1)[0][0]
        conditions = sorted({offer.condition for offer in product.offers})
        inferred = any("condition" in offer.inferred_fields for offer in product.offers)
        row = {
            "partner_id": product.partner_id,
            "title": product.title[:_MAX_COMPACT_TITLE],
            "price": min(o.price for o in product.offers if o.currency == currency),
            "currency": currency,
            "merchants": len({offer.merchant for offer in product.offers}),
            "condition": ", ".join(conditions) + (" (Shopify-inferred)" if inferred else ""),
        }
        if product.partner_id in self.detailed:
            row["detail_read"] = True
        return row

    def offer_shares(self, keys: list[str]) -> dict[str, int]:
        """How many offer rows each detail read shows (F82), within `max_listings_per_call` in
        all: first up to `_OFFER_FLOOR` each, newest read first, then the rows left to the newest
        reads, so the product the model just read shows all its offers whenever the bound allows
        and older reads keep a few."""
        left = self.limits.max_listings_per_call
        shares = dict.fromkeys(keys, 0)
        for cap in (_OFFER_FLOOR, None):
            for key in reversed(keys):
                wanted = len(self.records[key].offers) if cap is None else _OFFER_FLOOR
                extra = max(0, min(wanted, len(self.records[key].offers)) - shares[key])
                extra = min(extra, left)
                shares[key] += extra
                left -= extra
        return shares

    def snapshot(self) -> dict:
        """What the model reads at each step (F82): the products it read in detail, with their
        attributes and offers (rows shared by `offer_shares`), and the latest step's searches as
        compact rows; at most `max_listings_per_call` listings and as many offer rows in all.
        Earlier search hits drop out (their IDs stay selectable)."""
        budget = self.limits.max_listings_per_call
        keys = list(self.detailed)[-budget:]  # the newest reads, if ever more than the bound
        shares, read = self.offer_shares(keys), []
        for key in keys:
            product = self.records[key]
            self.show(product)
            read.append(self.full_view(product, shares[key]))
        slots, latest = budget - len(read), []
        for search in self.latest:
            rows = []
            for key in search.shown:
                if key in self.records and slots > 0:
                    self.show(self.records[key])
                    rows.append(self.compact_view(self.records[key]))
                    slots -= 1
            latest.append(
                {
                    "query": search.query,
                    "used_photo": search.use_image,
                    "showing": f"showing {len(rows)} of {search.returned} returned",
                    "results": rows,
                }
            )
        return {
            "latest_search": latest,
            "read_in_detail": read,
            "computed_comparisons": [
                c.tool_result() for c in self.comparisons if c.current(self.records)
            ],
            "remaining_model_steps": max(0, self.tool_steps - self.steps),
            "remaining_catalog_calls": max(0, self.limits.max_catalog_calls - self.catalog_calls),
            "notes": self.notes,
            "final_reply": FINAL_REPLY_REMINDER,
        }

    def remember(self, products: list[PartnerProduct], *, detail=False) -> list[str]:
        """Keeps valid catalog records. A search never replaces a product read in detail (its
        detail supersedes discovery); a detail read always replaces what a search found."""
        accepted = []
        for product in products:
            if not isinstance(product, PartnerProduct):
                self.note("The catalog returned an invalid product record; it was omitted.")
                continue
            if not detail and product.partner_id in self.detailed:  # before validation (review)
                accepted.append(product.partner_id)
                continue
            try:
                product = PartnerProduct.model_validate(product.model_dump(mode="json"))
            except ValidationError:
                self.forget(product.partner_id)
                self.note("The catalog returned an invalid product record; it was omitted.")
                continue
            key = product.partner_id
            if not product.offers:
                self.forget(key)
                continue
            if key not in self.records and len(self.records) >= _MAX_REMEMBERED:
                self.note("Additional product groups were omitted because of the result limit.")
                continue
            if len(product.model_dump_json().encode()) > _MAX_RECORD_BYTES:
                self.forget(key)
                self.note("Some catalog records were too large to include in the bounded report.")
                continue
            self.records[key] = product
            if detail:
                self.detailed.setdefault(key, None)
            accepted.append(key)
        return accepted

    def forget(self, key: str):
        self.records.pop(key, None)
        self.detailed.pop(key, None)

    def catalog_request(self, fn: Callable):
        if self.catalog_calls >= self.limits.max_catalog_calls:
            raise ValueError("catalog call limit reached")
        self.catalog_calls += 1  # Failed and timed-out attempts also spend a call.
        return _bounded(fn, self.deadline, "partner-catalog")

    def compare(self, args: dict) -> dict:
        if set(args) - {"target_partner_id", "target_offer_index", "partner_ids"}:
            raise ValueError("unexpected comparison arguments")
        ids = _unique_ids(args.get("partner_ids"), self.limits.max_listings_per_call)
        target_id, index = args.get("target_partner_id"), args.get("target_offer_index", 0)
        if not ids or not isinstance(target_id, str) or target_id not in ids:
            raise ValueError("the observed target product must be included in partner_ids")
        if any(key not in self.records or key not in self.detailed for key in ids):
            raise ValueError("get_product is required for each comparison product first")
        if type(index) is not int or not 0 <= index < len(self.records[target_id].offers):
            raise ValueError("invalid target offer index")
        if self.steps >= self.tool_steps:  # the wrap-up step is never the judge's
            raise ValueError("no model step remains for the comparables judge")
        products = [self.records[key].model_copy(deep=True) for key in ids]
        prepared = _bounded(
            lambda: prepare_partner_listings(products, _FX_CLIENT),
            self.deadline,
            "partner-fx",
        )
        # Locate the requested original offer using the adapter's stable identifier, without
        # making a separate FX request or inventing a target price for a missing conversion.
        from nackshop.partners.pricing import _listing_id

        target_record = self.records[target_id]
        target_key = _listing_id(target_record, target_record.offers[index])
        target = next(
            (entry.listing for entry in prepared.entries if entry.listing.listing_id == target_key),
            None,
        )
        if target is None:
            self.note(
                f"A comparison could not start: {len(prepared.excluded)} offer records lacked "
                "a usable USD conversion, including the selected target. "
                "Original currencies remain."
            )
            return {"status": "error", "message": "Selected target cannot be normalized to USD."}
        # Check conflicts BEFORE the limit; otherwise truncation could hide a contradictory
        # duplicate. Exact URL aliases across groups must not inflate the comparable count.
        by_id, by_url = {}, {}
        for entry in prepared.entries:
            listing = entry.listing
            if listing.listing_id in by_id and by_id[listing.listing_id] != listing:
                raise ValueError("conflicting duplicate listing identity")
            by_id[listing.listing_id] = listing
            signature = (
                listing.title,
                listing.condition_hint,
                entry.original_currency,
                entry.original_amount,
            )
            if listing.url in by_url and by_url[listing.url] != signature:
                raise ValueError("conflicting duplicate merchant URL")
            by_url[listing.url] = signature
        candidates, urls = [], set()
        for listing in [target, *prepared.listings]:
            if listing.url not in urls:
                urls.add(listing.url)
                candidates.append(listing)
        if len(candidates) < len(prepared.entries):
            self.note("Repeated offers with the same exact merchant URL were counted once.")
        omitted = max(0, len(candidates) - self.limits.max_listings_per_call)
        candidates = candidates[: self.limits.max_listings_per_call]
        self.steps += 1

        def judge_call():
            target_copy = target.model_copy(deep=True)
            candidate_copies = [li.model_copy(deep=True) for li in candidates]
            if self.judge is not None:
                return self.judge(target_copy, candidate_copies, self.question)
            # The default judge is bounded by what is left of the run, so an abandoned call
            # cannot keep running past it, and a failed call is told apart from real labels.
            run = run_judge(
                target_copy,
                candidate_copies,
                self.question,
                self.llm,
                model=self.model,
                timeout_s=max(0.1, self.deadline - _clock()),
            )
            if run.failure is not None:
                log.warning(
                    "partner comparison: the comparables judge gave no usable answer (%s)",
                    run.failure,
                )
            return _JUDGE_FAILED if run.failure is not None else run.judgments

        judged = _bounded(judge_call, self.deadline, "partner-judge")
        if judged is _JUDGE_FAILED:
            self.note(COULD_NOT_COMPARE_NOTE)
            return {"status": "error", "message": "The comparison could not be completed."}
        if not isinstance(judged, list) or any(not isinstance(j, JudgedListing) for j in judged):
            raise ValueError("judge did not return shared JudgedListing records")
        stats = tuple(compute_price_stats(candidates, judged, basis) for basis in ("new", "used"))
        comparison = Comparison(
            tuple(products), target, prepared, tuple(candidates), stats, omitted
        )
        self.comparisons.append(comparison)
        return {"status": "ok", "message": "Computed comparison is in the current snapshot."}

    def search(self, args: dict) -> dict:
        if set(args) - {"query", "use_image", "limit"}:
            raise ValueError("unexpected search arguments; buyer/location fields are forbidden")
        query = args.get("query")
        use_image = args.get("use_image", self.image is not None)
        limit = args.get("limit", min(20, self.limits.max_listings_per_call))
        if not isinstance(query, str) or len(query) > 500 or _PRIVATE_QUERY.search(query):
            raise ValueError("supply a short product-only query without buyer/location information")
        if type(use_image) is not bool or (use_image and self.image is None):
            raise ValueError("no supplied photo is available for this image search")
        if not query.strip() and not use_image:
            raise ValueError("supply a product query or use the available photo")
        if type(limit) is not int or not 1 <= limit <= self.limits.max_listings_per_call:
            raise ValueError("invalid search result limit")
        products = self.catalog_request(
            lambda: self.catalog.search(
                query,
                image=self.image if use_image else None,
                limit=limit,
            )
        )
        if not isinstance(products, list):
            raise ValueError("catalog search did not return a list")
        accepted = self.remember(products[:limit])
        top = tuple(accepted[:SHOWN_PER_SEARCH])
        for key in top:
            self.show(self.records[key])
        if self.step_searches is not None:
            self.step_searches.append(_Search(query, use_image, len(accepted), top))
        return {
            "status": "ok",
            "showing": f"showing {len(top)} of {len(accepted)} returned",
            "results": [
                {"partner_id": key, "title": self.records[key].title[:_MAX_COMPACT_TITLE]}
                for key in top
            ],
        }

    def dispatch(self, name: str, args: dict) -> dict:
        if name == "search_catalog":
            return self.search(args)
        if name == "get_product":
            if set(args) != {"partner_id"}:
                raise ValueError("get_product accepts only partner_id")
            key = args["partner_id"]
            if not isinstance(key, str) or key not in self.records or key not in self.shown:
                raise ValueError("get_product requires an already observed partner ID")
            try:
                product = self.catalog_request(lambda: self.catalog.get(key))
            except (
                CatalogError,
                APIError,
                httpx.HTTPError,
                TimeoutError,
                ConnectionError,
                _RunExpired,
            ):
                self.forget(key)
                raise
            if product is None:
                self.forget(key)
                self.note(
                    "A previously found product was unavailable when its details were refreshed."
                )
                return {"status": "not_found", "partner_ids": []}
            if not isinstance(product, PartnerProduct) or product.partner_id != key:
                self.forget(key)
                raise ValueError("catalog details did not match the requested product")
            return {"status": "ok", "partner_ids": self.remember([product], detail=True)}
        if name == "compare_offers":
            return self.compare(args)
        raise ValueError("unknown tool; no action taken")

    def final_draft(self, content: str):
        data = parse_final_reply(content)
        understood, prose, ids = data["query_understood"], data["text"], data["partner_ids"]
        selected = [key for key in ids if key in self.records and key in self.shown]
        # IDs it was never shown (mangled or invented), when it was shown some: repaired, not
        # taken as a choice of nothing. A shown product that is gone since is simply omitted.
        if ids and self.shown and not self.shown.intersection(ids):
            raise ValueError("none of its partner_ids was shown in this run")
        self.selected = selected
        self.chose_none = not ids
        if len(self.selected) != len(ids):
            self.note("Unrecognized or no-longer-available product references were omitted.")
        # A model-written request summary is not another route for invented prices into the
        # signed report. Numeric/financial summaries fall back to the original shopper text.
        # Numbers copied from an observed product title may stay (F49, F88).
        if qualitative_text(understood, self.titles) == understood.strip():
            self.understood = understood.strip()
        self.prose = qualitative_text(prose, self.titles)
        self.final_reply = content
        self.refused = refused_words(prose, self.titles) if self.prose == FALLBACK_TEXT else []

    def report_ids(self) -> list[str]:
        """The report's products (F83): the model's selection; without one, the products it read
        in detail; and the products of every current comparison."""
        compared = [c for c in self.comparisons if c.current(self.records)]
        if self.selected is not None:
            ids = list(self.selected)
            if self.chose_none:
                self.note(
                    "The search selected none of the listings it found; only its price "
                    "comparison's listings are shown."
                    if compared
                    else "The search selected none of the listings it found."
                )
        else:
            ids = [key for key in self.detailed if key in self.records]
            self.note(FALLBACK_DETAIL_NOTE if ids else FALLBACK_NONE_NOTE)
        for comparison in compared:
            ids.extend(p.partner_id for p in comparison.records if p.partner_id not in ids)
        return ids

    def finish(self) -> PartnerReport:
        current = [c for c in self.comparisons if c.current(self.records)]
        if len(current) != len(self.comparisons):
            self.note(
                "Earlier comparison numbers were omitted because the underlying listings changed."
            )
        records, size = [], 0
        for key in self.report_ids():
            record = self.records[key]
            record_bytes = len(record.model_dump_json().encode())
            if len(records) >= MAX_PARTNER_LISTINGS or size + record_bytes > _MAX_RECORD_BYTES:
                self.note("Some selected listings were left out to keep the report bounded.")
                continue
            records.append(record.model_copy(deep=True))
            size += record_bytes
        # Review Minor 7: a comparison whose listings were cut by the byte bound is left out too.
        kept = {record.partner_id for record in records}
        shown = [c for c in current if all(p.partner_id in kept for p in c.records)]
        if len(shown) != len(current):
            self.note("A price comparison was left out because its listings didn't fit the report.")
        parts = [f"I understood your request as: {self.understood}"]
        if records or self.prose != FALLBACK_TEXT:  # no "review the listings" over none (review)
            parts.append(self.prose)
        parts.extend(self.notes)
        if not records:
            parts.append("No usable partner listings were returned in this run.")
        else:
            parts.append(
                f"Returned {len(records)} partner product groups with original merchant currencies."
            )
            if any(o.inferred_fields for p in records for o in p.offers):
                parts.append(
                    "Fields marked Inferred come from Shopify and are not independently verified."
                )
            if any(p.source == "external" for p in records):
                parts.append(
                    "External offers are indexed from merchant websites; "
                    "check the merchant page for current availability."
                )
        for comparison in shown:
            section = comparison.text()
            if len("\n\n".join([*parts, section])) > _MAX_REPORT_CHARS - 200:
                parts.append(
                    "Further comparison sections were omitted because of the report limit."
                )
                break
            parts.append(section)
        if not shown:
            parts.append("No comparable-price statistics were computed in this run.")
        return PartnerReport(
            query_understood=self.understood,
            records=records,
            text="\n\n".join(parts),
            created_at=datetime.now(UTC),
            catalog_calls=self.catalog_calls,
        )

    def _ask(
        self,
        *,
        wrap_up: bool = False,
        repair: str | None = None,
        rewrite: list[str] | None = None,
    ):
        """One model step on the current snapshot: the reply's message, or None (with a note)
        when the reply is not a complete usable response. The wrap-up and repair steps offer no
        tools: they stay declared, because the transcript holds tool calls, but `tool_choice` is
        "none". A repair turn (F85) sends the unusable reply back with the reason and asks for
        only the final JSON; it is not counted against `max_steps`. A text repair (F91,
        `rewrite`: the refused words) sends the final reply back with those words and asks for
        the sentence again; it is a model step like any other, and it adds no note."""
        if repair is None:
            self.steps += 1
        snapshot = self.snapshot()
        if wrap_up:
            snapshot["wrap_up"] = True
        tail = []
        if repair is not None or rewrite is not None:
            content = self.unusable[0] if repair is not None and self.unusable else None
            content = self.final_reply if rewrite is not None else content
            if content:
                tail.append({"role": "assistant", "content": content[:16_000]})
            # No tools remain: the snapshot says so too (review Minor 5).
            snapshot.update(wrap_up=True, remaining_model_steps=0, remaining_catalog_calls=0)
            if repair is not None:
                snapshot["repair"] = repair_text(repair)
            else:
                # Only the text is asked for: no reminder of the three-key JSON (review M4).
                snapshot.pop("final_reply", None)
                snapshot["text_repair"] = text_repair_text(rewrite)
        request = {
            "model": self.model,
            "messages": self.base
            + self.transcript
            + tail
            + [{"role": "user", "content": json.dumps(snapshot, ensure_ascii=False)}],
            "tools": tool_specs(self.limits.max_listings_per_call),
            "max_tokens": 4096,
        }
        if wrap_up or repair is not None or rewrite is not None:
            request["tool_choice"] = "none"
        completion = _bounded(
            lambda: self.llm.chat.completions.create(**request), self.deadline, "partner-model"
        )
        choice = completion.choices[0] if completion.choices else None
        if (
            choice is None
            or choice.message.refusal
            or choice.finish_reason not in {"stop", "tool_calls"}
        ):
            if rewrite is None:  # a failed text repair keeps the fixed sentence, and no note
                self.unusable = (None, "the reply was incomplete")
                self.note(INCOMPLETE_NOTE)
            return None
        return choice.message

    def _final(self, content: str | None) -> bool:
        """Applies a final reply; False, with the reply kept for the repair turn, when it can't
        be used. The log names the reason and the length only: replies can quote merchants."""
        try:
            self.final_draft(content)
        except (ValueError, RecursionError) as error:
            reason = str(error) if isinstance(error, ValueError) else "nested too deeply"
            log.warning(
                "partner run: the final reply could not be used (%s; %s characters)",
                reason,
                len(content) if isinstance(content, str) else 0,
            )
            self.unusable = (content if isinstance(content, str) else None, reason)
            self.note(INVALID_FINAL_NOTE)
            return False
        if self.repaired:  # the repair worked: what went wrong before it is no longer news
            self.notes = [n for n in self.notes if n not in _REPAIRED_NOTES]
        return True

    def _run_tools(self, calls: list) -> bool:
        """Runs one step's tool calls into the transcript; False when their identifiers are
        invalid or repeated, which stops the run. A step with a successful search makes its
        searches the latest (F82)."""
        ids = [call.id for call in calls]
        if len(calls) > 50 or len(set(ids)) != len(ids) or any(key in self.call_ids for key in ids):
            self.unusable = (None, "its tool calls were invalid")
            self.note("Invalid or repeated tool-call identifiers stopped the search.")
            return False
        self.call_ids.update(ids)
        self.transcript.append(
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [call.model_dump(mode="json") for call in calls],
            }
        )
        self.step_searches = []
        try:
            for call in calls:
                try:
                    args = _json_object(call.function.arguments, 8192)
                    result = self.dispatch(call.function.name, args)
                except (
                    CatalogError,
                    APIError,
                    httpx.HTTPError,
                    TimeoutError,
                    ConnectionError,
                ) as error:
                    # The tool and the error type only: messages can name URLs or merchants.
                    log.warning(
                        "partner run: %s failed (%s)", call.function.name, type(error).__name__
                    )
                    result = {
                        "status": "error",
                        "message": "The requested service failed; no result was assumed.",
                    }
                    self.note(
                        "A service request failed; the search or comparison may be incomplete."
                    )
                except (ValueError, RecursionError):
                    result = {
                        "status": "error",
                        "message": "Invalid arguments, unavailable evidence, or exhausted "
                        "budget; no action completed.",
                    }
                    self.note(
                        "A tool request could not be completed with valid evidence "
                        "and the remaining budget."
                    )
                self.transcript.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.id,
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )
        finally:
            if self.step_searches:
                self.latest = self.step_searches
            self.step_searches = None
        return True

    def _explore(self) -> bool:
        """The tool loop. True when it stopped at the catalog-call or step limit before a final
        reply, so the wrap-up step follows."""
        while self.steps < self.tool_steps:
            if self.catalog_calls >= self.limits.max_catalog_calls:
                self.note("The catalog-call limit was reached; the search may be incomplete.")
                return True
            message = self._ask()
            if message is None:
                return False
            if not message.tool_calls:
                self._final(message.content)
                return False
            if not self._run_tools(message.tool_calls):
                return False
        self.note("The model-step limit was reached; the search or comparison may be incomplete.")
        return True

    def _wrap_up(self):
        """The reserved last step: no tools, so the model writes its final JSON from what it
        saw. Tool calls in its reply are not run and are no report."""
        message = self._ask(wrap_up=True)
        if message is None:
            return
        if message.tool_calls:
            self.unusable = (None, "it asked for tools after the search limit")
            self.note(NO_REPORT_NOTE)
            return
        self._final(message.content)

    def _repair(self):
        """One repair turn (F85) after a final reply that can't be used, or none: the reply and
        the reason go back, and the model writes only the final JSON."""
        self.repaired = True
        why = self.unusable[1] if self.unusable else "no final report was written"
        message = self._ask(repair=why)
        if message is None or message.tool_calls:
            return
        self._final(message.content)

    def _text_repair(self):
        """One text repair (F91) when the filter refused the final reply's text: the refused
        words go back with the reply, and the model writes the sentence again without them. It
        needs a model step left under `max_steps` and runs inside the run's time bound. A rewrite
        the filter refuses too, a reply without a usable "text", a failed call or the time limit
        keep the fixed sentence, with no note: the selection and the report stand. Logs name the
        outcome and the word count only, never the words or the text."""
        if not self.refused or self.selected is None or self.steps >= self.limits.max_steps:
            return
        try:
            message = self._ask(rewrite=self.refused)
        except (_RunExpired, APIError, httpx.HTTPError, TimeoutError, ConnectionError) as error:
            log.warning("partner run: the text repair failed (%s)", type(error).__name__)
            return
        try:
            text = _final_object(message.content, 16_000).get("text") if message else None
        except (ValueError, RecursionError, TypeError):
            text = None
        if message is None or message.tool_calls or not isinstance(text, str):
            log.warning("partner run: the text repair gave no usable text")
            return
        self.prose = qualitative_text(text, self.titles)
        kept = self.prose != FALLBACK_TEXT
        log.info("partner run: text repair for %s words, kept=%s", len(self.refused), kept)

    def execute(self) -> PartnerReport:
        try:
            if self._explore() and self.steps < self.limits.max_steps:
                self._wrap_up()
            if self.selected is None:
                self._repair()
            self._text_repair()
        except _RunExpired:
            self.note("The partner-search time limit was reached.")
        except (APIError, httpx.HTTPError, TimeoutError, ConnectionError) as error:
            log.warning("partner run: the model request failed (%s)", type(error).__name__)
            self.note("The model request failed; no other model call was made.")
        return self.finish()


def run_partner_search(
    history: list[dict],
    question: str,
    image: bytes | None,
    llm: ChatClient,
    catalog: PartnerCatalog,
    limits: PartnerLimits,
    *,
    model: str,
    judge: Callable[[Listing, list[Listing], str | None], list[JudgedListing]] | None = None,
) -> PartnerReport:
    """Search partners for `question` in a tool loop on `model`: it offers a `search_catalog`
    tool (argument `query`, plus any you add) and stops at a reply without tool calls, whose
    content is `{"query_understood", "text", "partner_ids"}` (text around that one object is
    discarded), or at a limit (still a report). The last step `limits.max_steps` allows is a
    wrap-up without tools, so a run that reaches the catalog-call or step limit still ends with
    the model's reply, in at most `max_steps` model calls (a text repair, F91, is one of them),
    plus one repair turn when the final reply can't be used or never came (F85). The report
    keeps the model's selection; without one, the products it read in detail; without those,
    none. Records come only from `catalog`
    results. Offers are judged, when you choose to, through `judge` (None: `judge_comparables`
    with the same `llm` and `model`).

    Acceptance test: tests/acceptance/partners/test_subagent.py.
    """
    return _Run(history, question, image, llm, catalog, limits, model, judge).execute()

"""The partner merchants subagent: its loop and its report (Prices & Partners seat;
ARCHITECTURE.md 7.4)."""

import json
import logging
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime

import httpx
from openai import APIError
from pydantic import ValidationError

from nackshop.contracts.llm import ChatClient
from nackshop.contracts.partners import PartnerCatalog, PartnerLimits, PartnerProduct, PartnerReport
from nackshop.contracts.pricing import JudgedListing, Listing
from nackshop.partners.client import CatalogError
from nackshop.partners.fx import FrankfurterClient
from nackshop.partners.pricing import prepare_partner_listings
from nackshop.partners.prompts import PARTNER_PROMPT, tool_specs
from nackshop.partners.reporting import Comparison, qualitative_text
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
_MAX_RECORD_BYTES = 96_000
_MAX_REPORT_CHARS = 16_000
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
    """The final reply's JSON object: the whole reply, or prose followed by exactly one JSON
    object, whose prose is discarded. A second object anywhere, text after the object, a
    duplicate key, an invalid final object, an unclosed "{" before the object (a wrapper around
    it) or anything but an object refuses the reply. Balanced braces that hold no valid JSON,
    such as "{not JSON}", count as prose."""
    try:
        return _json_object(content, max_chars)
    except json.JSONDecodeError:
        pass
    body, decoder, found = content.rstrip(), json.JSONDecoder(object_pairs_hook=_object), []
    index = body.find("{")
    while index >= 0:
        try:
            value, end = decoder.raw_decode(body, index)
        except json.JSONDecodeError:
            index = body.find("{", index + 1)
            continue
        found.append((value, index, end))  # a raw decode from "{" is always an object
        index = body.find("{", end)
    if len(found) != 1 or found[0][2] != len(body):
        raise ValueError("the final reply must end with exactly one JSON object")
    value, start, _ = found[0]
    if body[:start].count("{") > body[:start].count("}"):
        raise ValueError("an unclosed object encloses the final JSON object")
    return value


def parse_final_reply(content: str) -> dict:
    """The final reply's fields, checked as `final_draft` accepts them, before any filtering:
    `{"query_understood", "text", "partner_ids"}`, as the whole reply or after prose."""
    data = _final_object(content, 16_000)
    if set(data) != {"query_understood", "text", "partner_ids"}:
        raise ValueError("unexpected final report fields")
    understood, prose = data["query_understood"], data["text"]
    if not isinstance(understood, str) or not understood.strip() or len(understood) > 1000:
        raise ValueError("invalid query_understood")
    if not isinstance(prose, str):
        raise ValueError("invalid report text")
    return {**data, "partner_ids": _unique_ids(data["partner_ids"], 50)}


def _unique_ids(values: object, maximum: int) -> list[str]:
    if (
        not isinstance(values, list)
        or len(values) > maximum
        or any(
            not isinstance(value, str) or not value.strip() or len(value) > 200 for value in values
        )
    ):
        raise ValueError("invalid partner IDs")
    return list(dict.fromkeys(values))


class _Run:
    def __init__(self, history, question, image, llm, catalog, limits, model, judge):
        self.question, self.image, self.llm, self.catalog = question, image, llm, catalog
        self.limits, self.model, self.judge = limits, model, judge
        self.deadline = _clock() + limits.timeout_s
        self.steps = self.catalog_calls = 0
        # The last step `max_steps` allows is the wrap-up, which offers no tools, so a run that
        # reaches a limit still ends with the model's report; tool steps and judge calls share
        # the rest (a one-step run has no wrap-up).
        self.tool_steps = limits.max_steps - 1 if limits.max_steps > 1 else 1
        self.records: dict[str, PartnerProduct] = {}
        self.titles: set[str] = set()  # every title a snapshot showed the model in this run
        self.detailed: set[str] = set()
        self.comparisons: list[Comparison] = []
        self.notes: list[str] = []
        self.transcript: list[dict] = []
        self.call_ids: set[str] = set()
        self.understood = question.strip()[:1000] or "Products resembling the supplied photo"
        self.prose = "Review the returned merchant listings and their configuration and condition."
        self.selected: list[str] | None = None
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

    def snapshot(self) -> dict:
        remaining = self.limits.max_listings_per_call
        records = []
        for product in self.records.values():
            shown = product.offers[:remaining]
            attributes = {}
            for key, value in product.attributes.items():
                match = re.match(r"(?:inferred:)?offer:(\d+):", key)
                if match and int(match[1]) >= len(shown):
                    continue
                attributes[key[:100]] = value[:500]
                if len(attributes) >= 40:
                    break
            self.titles.add(product.title[:1000])  # the filter's model-number sources
            records.append(
                {
                    "partner_id": product.partner_id,
                    "title": product.title[:1000],
                    "source": product.source,
                    "attributes": attributes,
                    "detail_read": product.partner_id in self.detailed,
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
            )
            remaining -= len(shown)
        return {
            "catalog_snapshot": records,
            "computed_comparisons": [
                c.tool_result() for c in self.comparisons if c.current(self.records)
            ],
            "remaining_model_steps": max(0, self.tool_steps - self.steps),
            "remaining_catalog_calls": max(0, self.limits.max_catalog_calls - self.catalog_calls),
            "notes": self.notes,
        }

    def remember(self, products: list[PartnerProduct], *, detail=False) -> list[str]:
        accepted = []
        for product in products:
            if not isinstance(product, PartnerProduct):
                self.note("The catalog returned an invalid product record; it was omitted.")
                continue
            try:
                product = PartnerProduct.model_validate(product.model_dump(mode="json"))
            except ValidationError:
                self.forget(product.partner_id)
                self.note("The catalog returned an invalid product record; it was omitted.")
                continue
            if not product.offers:
                self.records.pop(product.partner_id, None)
                self.detailed.discard(product.partner_id)
                continue
            previous = self.records.get(product.partner_id)
            if previous is None and len(self.records) >= self.limits.max_listings_per_call:
                self.note("Additional product groups were omitted because of the result limit.")
                continue
            size = sum(
                len(p.model_dump_json().encode())
                for key, p in self.records.items()
                if key != product.partner_id
            ) + len(product.model_dump_json().encode())
            if size > _MAX_RECORD_BYTES:
                self.forget(product.partner_id)
                self.note("Some catalog records were too large to include in the bounded report.")
                continue
            self.records[product.partner_id] = product
            if detail:
                self.detailed.add(product.partner_id)
            elif previous != product:
                self.detailed.discard(product.partner_id)
            accepted.append(product.partner_id)
        return accepted

    def forget(self, key: str):
        self.records.pop(key, None)
        self.detailed.discard(key)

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

    def dispatch(self, name: str, args: dict) -> dict:
        if name == "search_catalog":
            if set(args) - {"query", "use_image", "limit"}:
                raise ValueError("unexpected search arguments; buyer/location fields are forbidden")
            query = args.get("query")
            use_image = args.get("use_image", self.image is not None)
            limit = args.get("limit", min(20, self.limits.max_listings_per_call))
            if not isinstance(query, str) or len(query) > 500 or _PRIVATE_QUERY.search(query):
                raise ValueError(
                    "supply a short product-only query without buyer/location information"
                )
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
            return {"status": "ok", "partner_ids": self.remember(products[:limit])}
        if name == "get_product":
            if set(args) != {"partner_id"}:
                raise ValueError("get_product accepts only partner_id")
            key = args["partner_id"]
            if not isinstance(key, str) or key not in self.records:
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
                self.records.pop(key, None)
                self.detailed.discard(key)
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
        self.selected = [key for key in ids if key in self.records]
        if len(self.selected) != len(ids):
            self.note("Unrecognized or no-longer-available product references were omitted.")
        # A model-written request summary is not another route for invented prices into the
        # signed report. Numeric/financial summaries fall back to the original shopper text.
        # Model numbers copied from an observed product title may stay.
        if qualitative_text(understood, self.titles) == understood.strip():
            self.understood = understood.strip()
        self.prose = qualitative_text(prose, self.titles)

    def finish(self) -> PartnerReport:
        ids = list(self.records) if self.selected is None else list(self.selected)
        current = [c for c in self.comparisons if c.current(self.records)]
        if len(current) != len(self.comparisons):
            self.note(
                "Earlier comparison numbers were omitted because the underlying listings changed."
            )
        for comparison in current:
            for product in comparison.records:
                if product.partner_id not in ids:
                    ids.append(product.partner_id)
        records = [self.records[key].model_copy(deep=True) for key in ids]
        parts = [f"I understood your request as: {self.understood}", self.prose]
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
        for comparison in current:
            section = comparison.text()
            if len("\n\n".join([*parts, section])) > _MAX_REPORT_CHARS - 200:
                parts.append(
                    "Further comparison sections were omitted because of the report limit."
                )
                break
            parts.append(section)
        if not current:
            parts.append("No comparable-price statistics were computed in this run.")
        return PartnerReport(
            query_understood=self.understood,
            records=records,
            text="\n\n".join(parts),
            created_at=datetime.now(UTC),
            catalog_calls=self.catalog_calls,
        )

    def _ask(self, *, wrap_up: bool = False):
        """One model step on the current snapshot: the reply's message, or None (with a note)
        when the reply is not a complete usable response. The wrap-up step offers no tools: they
        stay declared, because the transcript holds tool calls, but `tool_choice` is "none"."""
        self.steps += 1
        snapshot = self.snapshot()
        if wrap_up:
            snapshot["wrap_up"] = True
        request = {
            "model": self.model,
            "messages": self.base
            + self.transcript
            + [{"role": "user", "content": json.dumps(snapshot, ensure_ascii=False)}],
            "tools": tool_specs(self.limits.max_listings_per_call),
            "max_tokens": 4096,
        }
        if wrap_up:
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
            self.note(
                "The model did not return a complete usable response; available results are shown."
            )
            return None
        return choice.message

    def _final(self, content: str | None):
        try:
            self.final_draft(content)
        except (ValueError, RecursionError):
            self.note(
                "The model's final report could not be validated; available results are shown."
            )

    def _run_tools(self, calls: list) -> bool:
        """Runs one step's tool calls into the transcript; False when their identifiers are
        invalid or repeated, which stops the run."""
        ids = [call.id for call in calls]
        if len(calls) > 50 or len(set(ids)) != len(ids) or any(key in self.call_ids for key in ids):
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
                log.warning("partner run: %s failed (%s)", call.function.name, type(error).__name__)
                result = {
                    "status": "error",
                    "message": "The requested service failed; no result was assumed.",
                }
                self.note("A service request failed; the search or comparison may be incomplete.")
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
            self.note(
                "The model did not write its report after the search limit; "
                "available results are shown."
            )
            return
        self._final(message.content)

    def execute(self) -> PartnerReport:
        try:
            if self._explore() and self.steps < self.limits.max_steps:
                self._wrap_up()
        except _RunExpired:
            self.note("The partner-search time limit was reached; available results are shown.")
        except (APIError, httpx.HTTPError, TimeoutError, ConnectionError) as error:
            log.warning("partner run: the model request failed (%s)", type(error).__name__)
            self.note(
                "The model request failed; available results are shown without another model call."
            )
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
    content is `{"query_understood", "text", "partner_ids"}` (prose before that one object is
    discarded), or at a limit (still a report). The last step `limits.max_steps` allows is a
    wrap-up without tools, so a run that reaches the catalog-call or step limit still ends with
    the model's reply, in at most `max_steps` model calls. Records come only from `catalog`
    results. Offers are judged, when you choose to, through `judge` (None: `judge_comparables`
    with the same `llm` and `model`).

    Acceptance test: tests/acceptance/partners/test_subagent.py.
    """
    return _Run(history, question, image, llm, catalog, limits, model, judge).execute()

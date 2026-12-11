"""The FastAPI app (ARCHITECTURE.md Sections 8 and 9): `POST /api/chat`, `POST /api/partners`,
`GET /api/products/{catalog}/{product_id}` and `GET /api/health`. Run with
`uvicorn --factory nackshop.api.app:create_app` (`make api`).

`GET /api/health` says which retriever answers (`fixture` or `atlas`) and which catalogs it can
search. `create_app()` raises `RetrieverStartupError` when real store search is configured but the
project catalog can't serve (F44), so the API refuses to start rather than answer from nothing.

Both POST routes take a `ChatRequest` and stream server-sent events. Admission (`admit`) runs as a
dependency, so every refusal happens before streaming starts: it is one `error` event, sent as an
SSE body with its status (413, 400, 429 or 503), which the web client reads like a stream. Once a
turn streams, its status is 200 and a failure is one `error` event inside the stream.

Partners turn on only through `/api/partners`: `/api/chat` reads the partner flag from the signed
state and has no field that could set it (F12). A state token that doesn't verify is always
refused with `bad_state`, never replaced by a fresh one.

A stopped conversation (a signed state with `locked` on, F97) is refused on both routes once its
state verifies: the stream is one `stopped` event with the fixed notice and a `done` that cost
nothing, with status 200, so the client reads it like the turn that stopped. Nothing else runs:
no first read, no model, no partner search; the trace is logged as for any turn. A request with
no state is a new conversation.

Each turn logs one trace document, redacted, when its stream ends, and then re-reads the budget,
both inside the response: Cloud Run gives an instance CPU only while a request is open.

What earlier turns carry (decision drafted as F77, `nackshop.agent.carry`) is read last in
admission and never refuses a request: each earlier answer's signed turn record is verified
against the state's conversation, and each earlier typed question's photo decoded like this
turn's, within the last `carried_turns` turns; one that fails is dropped and logged. The trace
keeps their counts, sizes and the photos' hashes, never a record or a photo.

`GET /api/products/{catalog}/{product_id}` is the product detail view's data (F54): one store
product as a `ProductDetail` (`nackshop.api.detail`), read through the retriever's `get_products`
and the color table, with no model call. A refusal is the same one `error` event as the chat
routes' refusals: 404 (`not_found`) for a catalog that isn't `project-2020` or `extended-2023`, an
ID that isn't an ASIN, or a product that isn't in that catalog; 429 past its own per-client limit,
sized for browsing (the `detail_rate_per_*` settings), apart from the chat limit; 503 when the
catalog can't be read, with nothing of the database error in the body.
"""

import asyncio
import logging
import re
import time
from collections.abc import AsyncIterator, Callable, Iterable, Iterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from fastapi.sse import EventSourceResponse, ServerSentEvent
from pymongo import MongoClient

from nackshop.agent.carry import NOTHING_CARRIED, Carried, verified_records, window_start
from nackshop.agent.intake import STOPPED_TEXT
from nackshop.agent.loop import run_partner_button, run_turn
from nackshop.agent.services import MONGO_OPTIONS, Services, build_services
from nackshop.agent.state import ConversationState, StateError
from nackshop.api.detail import build_detail
from nackshop.api.guards import BudgetFlag, RateLimiter, client_ip
from nackshop.api.models import ChatRequest
from nackshop.api.photo import PhotoError, ShopperPhoto, decode_photo
from nackshop.api.redact import ID_KEYS, redact_obj
from nackshop.api.sse import BUDGET_TEXT, ERROR_TEXT, error_body, to_sse
from nackshop.api.store import MemoryTraceStore, MongoTraceStore, TraceStore
from nackshop.config import DB_LIVE, Settings, get_settings
from nackshop.contracts.chat import ChatMessage
from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.events import (
    CartEvent,
    CitationEvent,
    DoneEvent,
    ErrorCode,
    ErrorEvent,
    Event,
    PartnerReportEvent,
    StateEvent,
    StoppedEvent,
)
from nackshop.contracts.products import PRODUCT_ID_PATTERN, Catalog
from nackshop.ledger.store import MongoLedger

log = logging.getLogger(__name__)

Kind = Literal["chat", "partners"]

# `/api/partners` refused while partner search isn't wired up: the store assistant itself works.
PARTNERS_UNAVAILABLE_TEXT = "Partner search is unavailable right now. Please try again shortly."

# The trace document's own ID is the trace ID: an identifier, never redacted.
_TRACE_ID_KEYS = ID_KEYS | {"_id"}

DETAIL_CATALOGS: tuple[Catalog, ...] = ("project-2020", "extended-2023")
# A product detail changes only with a catalog rebuild: the browser may keep it for an hour.
DETAIL_CACHE = "private, max-age=3600"
NOT_FOUND_TEXT = ERROR_TEXT["not_found"]
DETAIL_UNAVAILABLE_TEXT = "Product details are unavailable right now. Please try again shortly."
_ASIN = re.compile(PRODUCT_ID_PATTERN)
# The `ChatMessage` fields a trace never keeps: a signed record and a photo (F77).
_CARRIED_FIELDS = {"record", "photo"}


class ApiError(Exception):
    """A refused request: one `error` event with `code` and `message`, sent with `status` before
    any streaming. `message` defaults to the code's shopper-facing text."""

    def __init__(self, status: int, code: ErrorCode, message: str | None = None):
        self.status = status
        self.code: ErrorCode = code
        self.message = ERROR_TEXT[code] if message is None else message
        super().__init__(self.message)


@dataclass
class NackState:
    """What the app runs on (`app.state.nack`)."""

    settings: Settings
    services: Services
    traces: TraceStore
    limiter: RateLimiter
    budget: BudgetFlag
    detail_limiter: RateLimiter

    def refresh_budget(self) -> None:
        """Re-reads this day's, week's and month's spend from the ledger. Never raises: on a
        ledger error `BudgetFlag` keeps its last value, and any other failure is logged, so the
        flag fails open until a later read succeeds."""
        try:
            self.budget.refresh(self.services.ledger, self.settings.today(), self.settings.timezone)
        except Exception:
            log.exception("budget refresh failed: the flag keeps its last value")


@dataclass(frozen=True)
class Admitted:
    """A request that passed every check: what its turn runs on. `carried` is what earlier turns
    carry, verified; `carried_trace` what the trace keeps of it."""

    messages: list[ChatMessage]
    state: ConversationState
    photo: ShopperPhoto | None
    trace_id: str
    carried: Carried = NOTHING_CARRIED
    carried_trace: dict | None = None


def admit(kind: Kind) -> Callable[[ChatRequest, Request], Admitted]:
    """The admission dependency of `/api/chat` or `/api/partners`. Each check raises `ApiError`,
    in this order (a request refused by the first two isn't counted by the rate limit):

    1. 413 `too_long`: the last typed user message (a pressed button is blank, and must not hide
       the question before it), the number of messages or their total length, citations
       included (`_history_chars`: the prompt and the trace carry them too).
    2. 400 `bad_request`: `/api/chat` must end with a user message that is typed or a Checkout
       press: a typed one has words or a photo, a Checkout press comes without a photo, and a
       Partners press is refused (it belongs to `/api/partners`). `/api/partners` must end with
       the Partners press, and the last typed user message must have words, or a photo must come
       with the request (the search is for that message, or for the photo): in `photo`, or on that
       message (`ChatMessage.photo`), so a client that re-feeds it sends the bytes once. On either
       route this turn's photo comes in `photo`, never on the last message.
    3. 429 `rate_limited`, per client IP.
    4. 503 `budget_exhausted`, naming the longest period whose budget is spent.
    5. 400 `bad_state`: the state token doesn't verify. No token is a fresh conversation.
       A verified state that is locked is admitted at once, with no photo and nothing carried:
       the route answers it with `stopped` (module docstring), and the checks below don't run.
    6. 400 `bad_photo` or 413 `photo_too_large`.
    7. `/api/partners` only: 503 `unavailable` while partner search isn't wired up, and 429
       `partner_limit` once the state holds `max_partner_runs` reports.

    Then what earlier turns carry (`_carried`), which drops what fails and never refuses.
    """

    def admission(body: ChatRequest, request: Request) -> Admitted:
        nack: NackState = request.app.state.nack
        settings = nack.settings
        messages = body.messages
        last_typed = next(
            (m for m in reversed(messages) if m.role == "user" and m.kind == "text"), None
        )
        if (
            (last_typed is not None and len(last_typed.content) > settings.max_message_chars)
            or len(messages) > settings.max_history
            or _history_chars(messages) > settings.max_history_chars
        ):
            raise ApiError(413, "too_long")
        # `/api/partners`: the search's photo, on top or on the question it goes with.
        question_photo = last_typed.photo if kind == "partners" and last_typed else None
        if kind == "partners":
            asks = last_typed is not None and bool(last_typed.content.strip())
            photo_sent = body.photo is not None or question_photo is not None
            bad = messages[-1].kind != "partners" or not (asks or photo_sent)
        else:
            last = messages[-1] if messages else None
            bad = (
                last is None
                or last.role != "user"
                or last.kind == "partners"
                or (last.kind == "checkout" and body.photo is not None)
                or (last.kind == "text" and not last.content.strip() and body.photo is None)
            )
        if bad or (messages and messages[-1].photo is not None):
            raise ApiError(400, "bad_request")
        if not nack.limiter.allow(client_ip(request), time.monotonic()):
            raise ApiError(429, "rate_limited")
        if (period := nack.budget.period) is not None:
            raise ApiError(503, "budget_exhausted", BUDGET_TEXT[period])
        state = _verified_state(body.state, nack)
        if state.locked:  # a stopped conversation: the route sends `stopped`, nothing else runs
            return Admitted(messages=messages, state=state, photo=None, trace_id=uuid4().hex)
        photo = _decoded_photo(body.photo if body.photo is not None else question_photo, settings)
        if kind == "partners":
            if not nack.services.partners_wired:
                raise ApiError(503, "unavailable", PARTNERS_UNAVAILABLE_TEXT)
            if len(state.partner_reports) >= settings.max_partner_runs:
                raise ApiError(429, "partner_limit")
        carried, carried_trace = _carried(messages, state, nack)
        return Admitted(
            messages=messages,
            state=state,
            photo=photo,
            trace_id=uuid4().hex,
            carried=carried,
            carried_trace=carried_trace,
        )

    return admission


def create_app(
    *,
    settings: Settings | None = None,
    services: Services | None = None,
    traces: TraceStore | None = None,
) -> FastAPI:
    """The app. Without arguments: `get_settings()`, `build_services(settings)`, and traces in
    `adsp32027_live` when `MONGO_URI_PROJECT` is set (else in memory)."""
    settings = get_settings() if settings is None else settings
    services = build_services(settings) if services is None else services
    nack = NackState(
        settings=settings,
        services=services,
        traces=_trace_store(settings, services) if traces is None else traces,
        limiter=RateLimiter(
            [
                (settings.rate_per_minute, 60),
                (settings.rate_per_ten_minutes, 600),
                (settings.rate_per_hour, 3600),
                (settings.rate_per_day, 86_400),
            ]
        ),
        budget=BudgetFlag(
            settings.daily_budget_usd, settings.weekly_budget_usd, settings.monthly_budget_usd
        ),
        detail_limiter=RateLimiter(detail_limits(settings)),
    )

    async def refresh_budget_forever() -> None:
        """Re-reads the budget every `budget_refresh_s`; a failed read is logged, and the loop
        carries on."""
        while True:
            await asyncio.sleep(settings.budget_refresh_s)
            try:
                await asyncio.to_thread(nack.refresh_budget)
            except Exception:
                log.exception("budget refresh failed; the loop carries on")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if settings.openrouter_api_key is None:
            log.warning("OPENROUTER_API_KEY is not set: model calls through OpenRouter will fail")
        if settings.state_secret is None:
            log.warning("STATE_SECRET is not set: conversations won't survive a restart")
        # Before the first request, so a fresh instance starts from the spend so far. If the
        # ledger can't be read, the flag keeps its value (here: not over): the API fails open
        # until a later refresh succeeds.
        await asyncio.to_thread(nack.refresh_budget)
        task = asyncio.create_task(refresh_budget_forever())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    app = FastAPI(title="NACK", lifespan=lifespan, max_body_size=settings.max_request_bytes)
    app.state.nack = nack
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type"],
    )

    async def refused(request: Request, error: ApiError) -> Response:
        return _error_response(error.status, error.code, error.message)

    async def invalid(request: Request, error: RequestValidationError) -> Response:
        return _error_response(400, "bad_request", ERROR_TEXT["bad_request"])

    app.add_exception_handler(ApiError, refused)
    app.add_exception_handler(RequestValidationError, invalid)

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        """Up, and what store search runs on: the retriever's kind and the catalogs it can
        search (an extended range that isn't built is missing from the list)."""
        return {
            "status": "ok",
            "retriever": services.retriever_kind,
            "catalogs": list(services.live_catalogs),
        }

    @app.get("/api/products/{catalog}/{product_id}")
    def product_detail(catalog: str, product_id: str, request: Request) -> Response:
        """One store product for the detail view (module docstring): checked, limited, read."""
        if catalog not in DETAIL_CATALOGS or not _ASIN.fullmatch(product_id):
            raise ApiError(404, "not_found")
        if not nack.detail_limiter.allow(client_ip(request), time.monotonic()):
            raise ApiError(429, "rate_limited")
        try:
            records = services.retriever.get_products([product_id])
        except Exception as error:
            log.warning(
                "product detail %s/%s: the catalog could not be read (%s)",
                catalog,
                product_id,
                type(error).__name__,
            )
            raise ApiError(503, "unavailable", DETAIL_UNAVAILABLE_TEXT) from error
        record = next((r for r in records if r.id == product_id and r.catalog == catalog), None)
        if record is None:
            raise ApiError(404, "not_found")
        try:
            detail = build_detail(record, _color_row(services.colors, product_id))
        except Exception as error:
            log.exception("product detail %s/%s could not be built", catalog, product_id)
            raise ApiError(500, "internal") from error
        return Response(
            detail.model_dump_json(),
            media_type="application/json",
            headers={"Cache-Control": DETAIL_CACHE},
        )

    @app.post("/api/chat", response_class=EventSourceResponse)
    def chat(admitted: Annotated[Admitted, Depends(admit("chat"))]) -> Iterable[ServerSentEvent]:
        steps: list[dict] = []
        if admitted.state.locked:
            events = _stopped(admitted.trace_id)
        else:
            events = run_turn(
                admitted.messages,
                state=admitted.state,
                photo=admitted.photo.data if admitted.photo else None,
                services=nack.services,
                settings=settings,
                trace_id=admitted.trace_id,
                trace=steps,
                carried=admitted.carried,
            )
        yield from _stream(nack, "chat", admitted, events, steps)

    @app.post("/api/partners", response_class=EventSourceResponse)
    def partners(
        admitted: Annotated[Admitted, Depends(admit("partners"))],
    ) -> Iterable[ServerSentEvent]:
        steps: list[dict] = []
        if admitted.state.locked:
            events = _stopped(admitted.trace_id)
        else:
            events = run_partner_button(
                admitted.messages,
                state=admitted.state,
                photo=admitted.photo.data if admitted.photo else None,
                services=nack.services,
                settings=settings,
                trace_id=admitted.trace_id,
                trace=steps,
                carried=admitted.carried,
            )
        yield from _stream(nack, "partners", admitted, events, steps)

    return app


# --- helpers -----------------------------------------------------------------------------------


def _history_chars(messages: list[ChatMessage]) -> int:
    """The history's length for `max_history_chars`: every message's text and citations."""
    return sum(len(m.content) + sum(len(c) for c in m.citations) for m in messages)


def detail_limits(settings: Settings) -> list[tuple[int, float]]:
    """The product detail route's per-client limits as (count, window_s) pairs, from settings."""
    return [
        (settings.detail_rate_per_minute, 60),
        (settings.detail_rate_per_hour, 3600),
        (settings.detail_rate_per_day, 86_400),
    ]


def _color_row(colors: Any, product_id: str) -> ColorRecord | None:
    """The product's row in the color table, or None (no table, no row, or a table that fails:
    the detail is shown without colors rather than not at all)."""
    if colors is None:
        return None
    try:
        return colors.get(product_id)
    except Exception:
        log.warning("the color row of %s could not be read", product_id)
        return None


def _error_response(status: int, code: ErrorCode, message: str) -> Response:
    return Response(error_body(code, message), status_code=status, media_type="text/event-stream")


def _stopped(trace_id: str) -> Iterator[Event]:
    """A stopped conversation's answer to any request (module docstring): the fixed notice, then
    a `done` that cost nothing. The client keeps its locked state."""
    yield StoppedEvent(message=STOPPED_TEXT)
    yield DoneEvent(cost_usd=0, trace_id=trace_id)


def _verified_state(token: str | None, nack: NackState) -> ConversationState:
    if token is None:
        return ConversationState()
    try:
        return nack.services.signer.verify_state(token, max_bytes=nack.settings.max_state_bytes)
    except StateError as error:
        log.info("refused a state token: %s", error)
        raise ApiError(400, "bad_state") from error


def _carried(
    messages: list[ChatMessage], state: ConversationState, nack: NackState
) -> tuple[Carried, dict | None]:
    """What the request's earlier turns carry, verified (module docstring), and what the trace
    keeps of it (None when the request carries nothing). Never raises: whatever fails is dropped
    and logged."""
    settings = nack.settings
    sent_records = sum(1 for m in messages[:-1] if m.record is not None)
    sent_photos = sum(1 for m in messages[:-1] if m.photo is not None)
    if not sent_records and not sent_photos:
        return NOTHING_CARRIED, None
    if not settings.carry_tool_results:
        trace = {"off": True, "records_sent": sent_records, "photos_sent": sent_photos}
        return NOTHING_CARRIED, trace
    records, records_dropped = verified_records(
        messages,
        signer=nack.services.signer,
        settings=settings,
        conversation_id=state.conversation_id,
    )
    start = window_start(messages, settings.carried_turns)
    photos: dict[int, bytes] = {}
    kept: list[dict | None] = []
    photos_dropped = 0
    for index, message in enumerate(messages[:-1]):
        if message.photo is None:
            continue
        if index < start:
            photos_dropped += 1
            continue
        try:
            photo = decode_photo(message.photo, settings)
        except PhotoError as error:
            photos_dropped += 1
            log.info("dropped an earlier photo that couldn't be used: %s", error.code)
            continue
        photos[index] = photo.data
        kept.append(_photo_record(photo))
    trace = {
        "records": len(records),
        "records_dropped": records_dropped,
        "record_bytes": sum(len(m.record or "") for m in messages[:-1]),
        "photos": kept,
        "photos_dropped": photos_dropped,
    }
    return Carried(records=records, photos=photos), trace


def _decoded_photo(b64: str | None, settings: Settings) -> ShopperPhoto | None:
    if b64 is None:
        return None
    try:
        return decode_photo(b64, settings)
    except PhotoError as error:
        raise ApiError(413 if error.code == "photo_too_large" else 400, error.code) from error


def _stream(
    nack: NackState,
    kind: Kind,
    admitted: Admitted,
    events: Iterator[Event],
    steps: list[dict],
) -> Iterator[ServerSentEvent]:
    """The turn's events as server-sent events. When the stream ends, however it ends (finished,
    failed, or the client gone), the turn's trace is logged and the budget re-read. The turn's
    own stream never raises; anything that still escapes here ends it with one internal error.

    In the trace, `partners_on` is the flag of the state the request carried, `error` says
    whether the shopper got an `error` event, and `cost_usd` is the `done` event's (a turn that
    ended without one: what its recorded model calls cost; the ledger has every call)."""
    started, created_at = time.monotonic(), datetime.now(UTC)
    records: list[dict] = []
    done: DoneEvent | None = None
    failed = False
    try:
        for event in events:
            _record(records, event, admitted.trace_id)
            if isinstance(event, DoneEvent):
                done = event
            elif isinstance(event, ErrorEvent):
                failed = True
            yield to_sse(event)
    except Exception:
        log.exception("%s turn %s failed outside the loop", kind, admitted.trace_id)
        failed = True
        failure = ErrorEvent(code="internal", message=ERROR_TEXT["internal"])
        _record(records, failure, admitted.trace_id)
        yield to_sse(failure)
    finally:
        doc = {
            "_id": admitted.trace_id,
            "conversation_id": admitted.state.conversation_id,
            "kind": kind,
            "turn": admitted.messages[-1].kind,
            "created_at": created_at,
            "latency_s": round(time.monotonic() - started, 3),
            "model": nack.settings.agent_model,
            "partners_on": admitted.state.partners_on,
            # A record and an earlier photo never reach the trace: `carried` keeps their counts.
            "messages": [
                message.model_dump(mode="json", exclude=_CARRIED_FIELDS)
                for message in admitted.messages
            ],
            "photo": _photo_record(admitted.photo),
            "carried": admitted.carried_trace,
            "events": records,
            "steps": steps,
            "cost_usd": done.cost_usd if done else _steps_cost(steps),
            "error": failed,
        }
        _log_trace(nack.traces, doc)
        nack.refresh_budget()


def _record(records: list[dict], event: Event, trace_id: str) -> None:
    """Adds an event to the turn's trace. A recording failure costs only that record (a
    placeholder keeps the order), never the shopper's turn."""
    try:
        records.append(_event_record(event))
    except Exception as error:
        log.warning(
            "trace %s: a %s event was not recorded: %s: %s",
            trace_id,
            event.type,
            type(error).__name__,
            error,
        )
        records.append({"type": event.type, "unrecorded": True})


def _event_record(event: Event) -> dict:
    """An event as the trace keeps it: the state token and the turn record by their sizes only;
    a partner report by its partner IDs, a citation by its product ID and catalog, and a cart by
    its product IDs, quantities and subtotal (the shopper saw the cards; traces stay small);
    anything else whole."""
    if isinstance(event, StateEvent):
        record = {"type": "state", "bytes": len(event.state)}
        if event.record is not None:
            record["record_bytes"] = len(event.record)
        return record
    if isinstance(event, PartnerReportEvent):
        ids = [record.partner_id for record in event.report.report.records]
        return {"type": "partner_report", "partner_ids": ids, "count": len(ids)}
    if isinstance(event, CitationEvent):
        return {"type": "citation", "product_id": event.product_id, "catalog": event.catalog}
    if isinstance(event, CartEvent):
        lines = event.cart.lines
        return {
            "type": "cart",
            "product_ids": [line.card.product_id for line in lines],
            "quantities": [line.quantity for line in lines],
            "subtotal": event.cart.subtotal,
        }
    return event.model_dump(mode="json")


def _photo_record(photo: ShopperPhoto | None) -> dict | None:
    """What the trace keeps of a photo: its hash and sizes, never its bytes."""
    if photo is None:
        return None
    return {
        "sha256": photo.sha256,
        "upload_bytes": photo.upload_bytes,
        "width": photo.width,
        "height": photo.height,
    }


def _steps_cost(steps: list[dict]) -> float:
    """What the trace's model calls cost."""
    return sum(r.get("cost_usd") or 0.0 for r in steps if r.get("type") == "model_call")


def _log_trace(traces: TraceStore, doc: dict) -> None:
    """Redacts and stores one trace document. Redaction refuses a value it can't see into, so it
    runs inside the same guard as the store: a trace that can't be logged is skipped with a
    warning, and never breaks the stream."""
    try:
        traces.log_turn(redact_obj(doc, keep_keys=_TRACE_ID_KEYS))
    except Exception as error:
        log.warning("trace %s was not logged: %s: %s", doc["_id"], type(error).__name__, error)


def _trace_store(settings: Settings, services: Services) -> TraceStore:
    """Traces in `adsp32027_live`: on the ledger's own `MongoClient` when the ledger is on MongoDB
    (one connection pool per instance), else on a client of their own; in memory without
    `MONGO_URI_PROJECT`."""
    if settings.mongo_uri_project is None:
        log.warning("MONGO_URI_PROJECT is not set: traces are kept in memory and lost on exit")
        return MemoryTraceStore()
    if isinstance(services.ledger, MongoLedger):
        # MongoLedger keeps its collection private; pymongo's collection knows its client.
        client = services.ledger._collection.database.client
    else:
        client = MongoClient(settings.mongo_uri_project.get_secret_value(), **MONGO_OPTIONS)
    return MongoTraceStore(client[DB_LIVE])

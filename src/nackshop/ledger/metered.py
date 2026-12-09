"""The metered chat client: wraps a `ChatClient`, forces zero-data-retention routing on every
OpenRouter call, and records one `LedgerEntry` per call.

A scoped client may carry a deadline (`time.monotonic()` seconds): a tool's budget. Each call
through it then waits at most what is left of that budget (the SDK's per-request `timeout`, never
sent to the model), and a call after the deadline is refused before it starts (`DeadlinePassed`).
A client without one adds no `timeout`.

A call the provider answers with HTTP 429 or a 5xx is repeated at most twice (`MAX_RETRIES`), after
the server's `Retry-After` or else about 1 s, then 2 s (jittered). The whole call, retries
included, stays inside the `timeout` it was given (the turn's remaining time, or a scoped
deadline): a retry that would leave under `MIN_RETRY_CALL_S` to wait for the answer is not made, and
the error is raised as it would be without retries. No other 4xx is repeated. A refused attempt is
never recorded: only the answered call is, once, at the cost the provider reports."""

import logging
import math
import random
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any

import openai
from openai.types.chat import ChatCompletion

from nackshop.config import Settings
from nackshop.contracts.ledger import Ledger, LedgerEntry
from nackshop.contracts.llm import ChatClient

log = logging.getLogger(__name__)

_monotonic = time.monotonic  # module-level so tests can freeze it
_sleep = time.sleep  # and skip the waits
_jitter = random.uniform  # and fix the jitter

MAX_RETRIES = 2  # a call answered 429 or 5xx is repeated at most twice
RETRY_BASE_S = 1.0  # the wait before the first retry without a Retry-After; doubles (1 s, 2 s)
RETRY_JITTER = 0.25  # the computed wait varies by up to +/-25%
MAX_RETRY_AFTER_S = 30.0  # a longer Retry-After is not waited for (the call fails as before)
MIN_RETRY_CALL_S = 3.0  # a retry must leave at least this long to wait for the answer


class DeadlinePassed(TimeoutError):
    """A scoped client's deadline passed before a call could start; nothing was sent."""


def openrouter_routing(settings: Settings) -> dict:
    """The OpenRouter `provider` object every call carries. Never add `service_tier` (it limits
    a whole request to one tier) or `seed` (Venice drops it).

    `require_parameters` is the switch for forced-JSON calls only: `MeteredChatClient` sends it
    on a call that carries `response_format` and drops it from every other call (tool-calling
    requests with it matched no endpoint: 404 "No endpoints found")."""
    routing: dict[str, Any] = {
        "zdr": True,
        "data_collection": "deny",
        "allow_fallbacks": settings.openrouter_allow_fallbacks,
        "quantizations": list(settings.openrouter_quantizations),
        "require_parameters": settings.openrouter_require_parameters,
    }
    if settings.openrouter_provider_order:
        routing["order"] = list(settings.openrouter_provider_order)
        routing["only"] = list(settings.openrouter_provider_order)
    return routing


@dataclass
class Meter:
    """The calls one chat turn made, shared by every client scoped from the same root."""

    trace_id: str | None
    entries: list[LedgerEntry] = field(default_factory=list)

    @property
    def cost_usd(self) -> float:
        return sum(entry.cost_usd for entry in self.entries)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class _Completions:
    def __init__(self, owner: "MeteredChatClient"):
        self._owner = owner

    def create(self, **kwargs: Any) -> ChatCompletion:
        return self._owner._create(kwargs)


class _Chat:
    def __init__(self, owner: "MeteredChatClient"):
        self.completions = _Completions(owner)


class MeteredChatClient:
    """A `ChatClient` that routes through `routing`, and records each call in `meter` and the
    ledger. `scoped` makes a sibling with another `who` and `purpose` on the same meter, and
    optionally a `deadline` (module docstring); a sibling never outlives its parent's deadline."""

    def __init__(
        self,
        inner: ChatClient,
        ledger: Ledger,
        meter: Meter,
        *,
        who: str,
        purpose: str,
        provider: str,
        routing: dict | None,
        list_prices: Mapping[str, tuple[float, float]],
        clock: Callable[[], datetime] = _utc_now,
        deadline: float | None = None,
    ):
        if provider == "openrouter" and not (
            isinstance(routing, dict) and routing.get("zdr") is True
        ):
            raise ValueError("an openrouter client needs routing with zdr=True")
        self._inner = inner
        self._ledger = ledger
        self.meter = meter
        self.who = who
        self._purpose = purpose
        self._provider = provider
        self._routing = routing
        self._list_prices = list_prices
        self._clock = clock
        self.deadline = deadline
        self.chat = _Chat(self)

    def scoped(
        self, *, who: str, purpose: str, deadline: float | None = None
    ) -> "MeteredChatClient":
        if deadline is None or (self.deadline is not None and self.deadline < deadline):
            deadline = self.deadline
        return MeteredChatClient(
            self._inner,
            self._ledger,
            self.meter,
            who=who,
            purpose=purpose,
            provider=self._provider,
            routing=self._routing,
            list_prices=self._list_prices,
            clock=self._clock,
            deadline=deadline,
        )

    def remaining_s(self) -> float | None:
        """Seconds left before the deadline (negative once it has passed); None without one."""
        return None if self.deadline is None else self.deadline - _monotonic()

    def _create(self, kwargs: dict[str, Any]) -> ChatCompletion:
        left = self.remaining_s()
        if left is not None:
            if left <= 0:
                raise DeadlinePassed(f"the {self.who} deadline passed before the model call")
            asked = kwargs.get("timeout")
            numeric = isinstance(asked, int | float) and not isinstance(asked, bool)
            kwargs = {**kwargs, "timeout": min(asked, left) if numeric else left}
        if self._routing is not None:
            extra_body = dict(kwargs.get("extra_body") or {})
            routing = dict(self._routing)
            if "response_format" not in kwargs:
                routing.pop("require_parameters", None)
            extra_body["provider"] = {**(extra_body.get("provider") or {}), **routing}
            kwargs = {**kwargs, "extra_body": extra_body}
        completion = self._create_with_retries(kwargs)
        entry = self._entry(kwargs["model"], completion)
        self.meter.entries.append(entry)
        try:
            self._ledger.record(entry)
        except Exception as error:
            log.warning("ledger: could not record a %s call: %s", entry.model, error)
        return completion

    def _create_with_retries(self, kwargs: dict[str, Any]) -> ChatCompletion:
        """One inner call, repeated after a 429 or a 5xx (module docstring). Nothing is recorded
        here: a refused attempt costs nothing, and the caller records the answered one."""
        budget = kwargs.get("timeout")
        numeric = isinstance(budget, int | float) and not isinstance(budget, bool)
        end = _monotonic() + budget if numeric else None
        retries = 0
        while True:
            try:
                return self._inner.chat.completions.create(**kwargs)
            except openai.APIStatusError as error:
                if retries >= MAX_RETRIES or not _retryable(error):
                    raise
                delay = _retry_delay(error, retries)
                left = None if end is None else end - _monotonic()
                if delay > MAX_RETRY_AFTER_S or (
                    left is not None and left - delay < MIN_RETRY_CALL_S
                ):
                    log.warning(
                        "model call %s from %s not repeated: waiting %.1f s leaves no time",
                        error.status_code,
                        self.who,
                        delay,
                    )
                    raise
                retries += 1
                log.warning(
                    "model call answered %s for %s; repeat %s of %s in %.1f s",
                    error.status_code,
                    self.who,
                    retries,
                    MAX_RETRIES,
                    delay,
                )
                _sleep(delay)
                if end is not None:
                    kwargs = {**kwargs, "timeout": end - _monotonic()}

    def _entry(self, model: str, completion: ChatCompletion) -> LedgerEntry:
        usage = completion.usage
        input_tokens = (usage.prompt_tokens if usage else 0) or 0
        output_tokens = (usage.completion_tokens if usage else 0) or 0
        reported = getattr(usage, "cost", None)
        cost, source = None, "list_price"
        if reported is not None:
            try:
                value = float(reported)
            except (TypeError, ValueError):
                value = math.nan
            if math.isfinite(value) and value >= 0:
                cost, source = value, "provider"
            else:
                log.warning("ledger: invalid provider cost %r; using the list price", reported)
        if cost is None:
            prices = self._list_prices.get(model)
            if prices is None:
                log.warning("ledger: no list price for model %r; recording $0", model)
                cost = 0.0
            else:
                cost = (input_tokens * prices[0] + output_tokens * prices[1]) / 1e6
        return LedgerEntry(
            time=self._clock(),
            who=self.who,
            purpose=self._purpose,
            provider=self._provider,
            model=model,
            request_id=completion.id,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost,
            cost_source=source,
            trace_id=self.meter.trace_id,
        )


def _retryable(error: openai.APIStatusError) -> bool:
    """A rate limit or a provider (server) error; any other 4xx is the caller's mistake."""
    return error.status_code == 429 or error.status_code >= 500


def _retry_delay(error: openai.APIStatusError, retries: int) -> float:
    """Seconds to wait before repeat number `retries + 1`: the server's `Retry-After`
    (delta-seconds or an HTTP date) when it is usable, else 1 s then 2 s, jittered."""
    value = error.response.headers.get("retry-after", "").strip()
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
    base = RETRY_BASE_S * 2**retries
    return base * _jitter(1 - RETRY_JITTER, 1 + RETRY_JITTER)

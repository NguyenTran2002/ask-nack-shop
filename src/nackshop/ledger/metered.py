"""The metered chat client: wraps a `ChatClient`, forces zero-data-retention routing on every
OpenRouter call, and records one `LedgerEntry` per call.

A scoped client may carry a deadline (`time.monotonic()` seconds): a tool's budget. Each call
through it then waits at most what is left of that budget (the SDK's per-request `timeout`, never
sent to the model), and a call after the deadline is refused before it starts (`DeadlinePassed`).
A client without one adds no `timeout`."""

import logging
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from openai.types.chat import ChatCompletion

from nackshop.config import Settings
from nackshop.contracts.ledger import Ledger, LedgerEntry
from nackshop.contracts.llm import ChatClient

log = logging.getLogger(__name__)

_monotonic = time.monotonic  # module-level so tests can freeze it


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
        completion = self._inner.chat.completions.create(**kwargs)
        entry = self._entry(kwargs["model"], completion)
        self.meter.entries.append(entry)
        try:
            self._ledger.record(entry)
        except Exception as error:
            log.warning("ledger: could not record a %s call: %s", entry.model, error)
        return completion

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

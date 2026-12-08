"""The cost ledger: one entry per model or embedding call, stored in `adsp32027_live`
(ARCHITECTURE.md Section 9)."""

from datetime import date, datetime
from typing import Literal, Protocol, Self, runtime_checkable

from pydantic import BaseModel, ConfigDict, Field, model_validator


class LedgerEntry(BaseModel):
    """`cost_source`: `provider` when the provider reports the charge, `list_price` when we
    compute it from published prices, `free` for calls recorded at $0 (Roar; Voyage inside the
    free allowance)."""

    model_config = ConfigDict(extra="forbid")

    time: datetime
    who: str  # which part of the system made the call
    purpose: str
    provider: str
    model: str
    request_id: str | None
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    pixels: int = Field(default=0, ge=0)
    cost_usd: float = Field(ge=0, allow_inf_nan=False)
    cost_source: Literal["provider", "list_price", "free"]
    trace_id: str | None = None  # the chat turn this call belongs to, when there is one

    @model_validator(mode="after")
    def _free_costs_nothing(self) -> Self:
        if self.cost_source == "free" and self.cost_usd != 0:
            raise ValueError(f"a free call costs $0, not ${self.cost_usd}")
        return self


@runtime_checkable
class Ledger(Protocol):
    """Where paid calls are recorded and the spend is read back."""

    def record(self, entry: LedgerEntry) -> None: ...

    def spend_by_day(self, since: date, tz: str) -> dict[str, float]:
        """Local `YYYY-MM-DD` in `tz` to USD, for the days from `since` on."""
        ...

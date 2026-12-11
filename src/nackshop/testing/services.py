"""Shared builders for tests of the agent and API (lead)."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from nackshop.agent.cards import ColorTable
from nackshop.agent.intake import FirstRead, GuardVerdict, IntakeNotes
from nackshop.agent.services import PartnerSearchFn, PriceStatsFn, Services
from nackshop.agent.state import StateSigner
from nackshop.config import Settings
from nackshop.contracts.partners import PartnerCatalog, PartnerProduct, PartnerReport
from nackshop.ledger.store import InMemoryLedger
from nackshop.testing.fixtures import fixture_colors, fixture_image, fixture_records
from nackshop.testing.llm import ScriptedLLM, ScriptedReply
from nackshop.testing.partners import FakePartnerCatalog, fixture_partner_products
from nackshop.testing.retriever import FixtureRetriever


def make_settings(**overrides) -> Settings:
    """Settings with a fixed test state secret; an override may replace the secret."""
    return Settings(**{"state_secret": "test-secret-0123456789abcdef", **overrides})


@dataclass
class Kit:
    """Services for one test, with the scripted model and the ledger it records into."""

    services: Services
    settings: Settings
    llm: ScriptedLLM
    ledger: InMemoryLedger


def fixture_retriever() -> FixtureRetriever:
    """A `FixtureRetriever` over both fixture catalogs, their colors and every fixture photo.
    The one place this retriever is built."""
    records = fixture_records("project-2020") + fixture_records("extended-2023")
    images = {record.id: fixture_image(record.catalog, record.id) for record in records}
    return FixtureRetriever(records, fixture_colors(), images)


def make_kit(
    replies: Sequence[ScriptedReply] = (),
    *,
    settings: Settings | None = None,
    price_stats: PriceStatsFn | None = None,
    partner_search: PartnerSearchFn | None = None,
    partner_catalog: PartnerCatalog | None = None,
) -> Kit:
    """A kit on `fixture_retriever()`, a `ScriptedLLM` playing `replies`, an in-memory ledger, a
    signer on the settings' state secret (`make_settings()` when none are given) and a color
    table over the fixture colors. With a `partner_search` and no `partner_catalog`, the catalog
    is a `FakePartnerCatalog` over the fixture partner products, so partner search is wired up."""
    settings = settings or make_settings()
    llm = ScriptedLLM(list(replies))
    ledger = InMemoryLedger()
    if partner_search is not None and partner_catalog is None:
        partner_catalog = FakePartnerCatalog(fixture_partner_products())
    services = Services(
        retriever=fixture_retriever(),
        chat=llm,
        ledger=ledger,
        signer=StateSigner(settings.state_secret.get_secret_value().encode()),
        price_stats=price_stats,
        partner_search=partner_search,
        partner_catalog=partner_catalog,
        retriever_kind="fixture",
        colors=ColorTable.from_records(fixture_colors()),
    )
    return Kit(services=services, settings=settings, llm=llm, ledger=ledger)


class _FakePartnerSearch:
    def __init__(self, products: list[PartnerProduct]):
        self._products = [product.model_copy(deep=True) for product in products]
        self.calls: list[dict[str, Any]] = []

    def __call__(
        self,
        history: list[dict],
        question: str,
        image: bytes | None,
        llm: Any,
        catalog: PartnerCatalog,
        limits: Any,
        *,
        model: str,
        judge: Any = None,
    ) -> PartnerReport:
        self.calls.append(
            {
                "history": history,
                "question": question,
                "image": image,
                "llm": llm,
                "catalog": catalog,
                "limits": limits,
                "model": model,
                "judge": judge,
            }
        )
        records = [product.model_copy(deep=True) for product in self._products]
        return PartnerReport(
            query_understood=question.strip() or "products like the shopper's photo",
            records=records,
            text=f"I found {len(records)} products at partner merchants.",
            created_at=datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
            catalog_calls=1,
        )


def fake_partner_search(products: list[PartnerProduct] | None = None) -> PartnerSearchFn:
    """A stand-in for `run_partner_search`: every call returns a report over
    `fixture_partner_products()` (or `products`), and its arguments are recorded in `.calls`
    (keys: history, question, image, llm, catalog, limits, model, judge)."""
    return _FakePartnerSearch(fixture_partner_products() if products is None else products)


class FakeFirstReader:
    """A stand-in for `nackshop.agent.intake.FirstReader`: every `read` returns `result` and
    records its arguments in `.calls` (keys: llm, text, photo). With no `result`, a read fails the
    test: for a turn that must never read first."""

    def __init__(self, result: FirstRead | None = None):
        self.result = result
        self.calls: list[dict[str, Any]] = []

    def read(self, llm: Any, settings: Settings, text: str, photo: bytes | None) -> FirstRead:
        self.calls.append({"llm": llm, "text": text, "photo": photo})
        if self.result is None:
            raise AssertionError("FakeFirstReader: this turn must not read first")
        return self.result


def first_read(
    notes: IntakeNotes | None = None,
    guard: GuardVerdict | None = None,
    *,
    seconds: float = 0.5,
) -> FirstRead:
    """A `FirstRead` as `FirstReader` returns it: a call with no result failed, here with a
    `TimeoutError`."""
    return FirstRead(
        notes=notes,
        guard=guard,
        intake_error=None if notes is not None else "TimeoutError",
        guard_error=None if guard is not None else "TimeoutError",
        seconds=seconds,
    )


def attack_read(evidence: str = "", technique: str = "override") -> FirstRead:
    """A first read whose guard found an attack (the intake's notes left out)."""
    return first_read(guard=GuardVerdict(attack=True, technique=technique, evidence=evidence))

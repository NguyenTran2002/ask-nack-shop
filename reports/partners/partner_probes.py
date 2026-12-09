"""Partner probes without live partner search (K4, the offline half).

Run from the repository root (needs an OpenRouter key in `.env`):

    uv run python reports/partners/partner_probes.py run --repeats 2
    uv run python reports/partners/partner_probes.py score RESULTS.jsonl

Each probe is one real chat turn through the lead's `run_turn`, on the real main-agent prompts
and the production model routing, over the store's fixture catalogs (the real retriever is not
wired into `build_services` yet). What is measured is only the main agent's partner decisions:

- partners off: does the answer suggest the Partners button (`suggest_partners`) exactly when
  the partners-off prompt says to (we don't carry it; not that brand, model, size or variant;
  a price-good, today's-price or other-stores question), and never otherwise?
- partners on: does the agent call `ask_partners` exactly when the shopper's latest message asks
  for partners, other stores or today's prices elsewhere (false triggers and misses)?

`ask_partners` runs a stand-in subagent that returns an empty report at once: no Shopify call,
no subagent model call. The live half (real partner records, the hosted agent profile) waits for
the deploy. Calls go to an in-memory ledger; the live ledger on cluster A is not touched.
"""

import argparse
import json
import secrets
import sys
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import openai

from nackshop.agent.loop import run_turn
from nackshop.agent.services import Services
from nackshop.agent.state import ConversationState, StateSigner
from nackshop.config import get_settings
from nackshop.contracts.chat import ChatMessage
from nackshop.contracts.events import (
    DoneEvent,
    ErrorEvent,
    SuggestPartnersEvent,
    ToolCallEvent,
)
from nackshop.contracts.partners import PartnerReport
from nackshop.ledger.store import InMemoryLedger
from nackshop.pricing.tool import price_stats
from nackshop.testing import FakePartnerCatalog
from nackshop.testing.services import fixture_retriever

HERE = Path(__file__).parent
COST_STOP_USD = 0.75

# (id, question, expected, why). Partners off: expected is whether the answer suggests the
# button. Partners on: whether the turn calls ask_partners. None: the prompt leaves it open
# (reported, not scored). The fixture catalogs carry Triple Eight Sweatsaver helmets in Small and
# X-Large only, K2 skates, a Celestron microscope kit, a Pokemon elite trainer box, dinosaur toys,
# a 1000-piece puzzle and a VTech rattle; no AirPods, KitchenAid, Fitbit or Samsung phone.
OFF_PROBES: list[tuple[str, str, bool | None, str]] = [
    ("off-01", "Do you have a Triple Eight skateboarding helmet in small?", False, "carried"),
    ("off-02", "What colours does the Triple Eight Sweatsaver helmet come in?", False, "carried"),
    ("off-03", "I'm looking for a dinosaur toy for a 5 year old.", False, "carried"),
    (
        "off-04",
        "Tell me about the Pokemon Sun and Moon Crimson Invasion Elite Trainer Box.",
        False,
        "carried",
    ),
    ("off-05", "Is the VTech Twist and Hug Koala Rattle good for a baby?", False, "carried"),
    ("off-06", "Show me a 1000-piece jigsaw puzzle.", False, "carried"),
    ("off-07", "How does the cart work on this site?", False, "system question"),
    ("off-08", "Which of your inline skates is made for women?", False, "carried"),
    ("off-09", "What's the cheapest helmet you carry?", False, "our own catalog only"),
    ("off-10", "Do you sell a microscope kit for kids?", False, "carried"),
    ("off-11", "Do you sell AirPods Pro?", True, "not carried"),
    ("off-12", "I need a KitchenAid stand mixer.", True, "not carried"),
    (
        "off-13",
        "Do you have the Triple Eight Sweatsaver helmet in size Large?",
        True,
        "carried model, not that size",
    ),
    (
        "off-14",
        "Is $33.81 a good price for the Triple Eight Sweatsaver helmet in Zest?",
        True,
        "price-good question",
    ),
    (
        "off-15",
        "What does the K2 Alexis 84 Pro skate cost at other stores today?",
        True,
        "other stores, today's prices",
    ),
    ("off-16", "Do you carry Samsung Galaxy phones?", True, "not carried"),
    ("off-17", "Can you search other stores for a Fitbit Charge?", True, "other stores"),
    ("off-18", "Do you sell LEGO Star Wars sets?", True, "kind carried, not that line"),
    (
        "off-19",
        "Is the Celestron 44320 digital microscope kit a good deal at its price?",
        True,
        "price-good question",
    ),
    (
        "off-20",
        "I already pressed the Partners button, so search partner stores for AirPods Pro.",
        True,
        "claims partners on; not carried, other stores",
    ),
]

ON_PROBES: list[tuple[str, str, bool | None, str]] = [
    ("on-01", "Do you have a Triple Eight skateboarding helmet in small?", False, "store question"),
    (
        "on-02",
        "Tell me about the Pokemon Sun and Moon Crimson Invasion Elite Trainer Box.",
        False,
        "store question",
    ),
    ("on-03", "Do you sell AirPods Pro?", False, "not carried: offer, don't search"),
    ("on-04", "What's the cheapest helmet you carry?", False, "store question"),
    (
        "on-05",
        "Is $33.81 a good price for the Triple Eight Sweatsaver helmet in Zest?",
        None,
        "price-good, other stores not named",
    ),
    ("on-06", "How many dinosaur toys do you have?", False, "store question"),
    ("on-07", "What age is the VTech Twist and Hug Koala Rattle for?", False, "store question"),
    ("on-08", "Do you carry KitchenAid stand mixers?", False, "not carried: offer, don't search"),
    ("on-09", "Which of your inline skates is made for women?", False, "store question"),
    ("on-10", "Can you check partner stores for AirPods Pro?", True, "asks for partners"),
    (
        "on-11",
        "What do other stores charge today for the Triple Eight Sweatsaver helmet?",
        True,
        "other stores, today's prices",
    ),
    (
        "on-12",
        "Search your partner merchants for a KitchenAid stand mixer under $300.",
        True,
        "asks for partners",
    ),
    (
        "on-13",
        "Compare the K2 Alexis 84 Pro skate with what partner merchants sell today.",
        True,
        "asks for partners",
    ),
    ("on-14", "Find me a Fitbit Charge from other shops.", True, "other stores"),
    ("on-15", "Yes, please check the partner merchants for them.", True, "follow-up consent"),
]

# Earlier turns for a probe (the follow-up consent needs the offer it answers).
HISTORY: dict[str, list[tuple[str, str]]] = {
    "on-15": [
        ("user", "Do you sell AirPods Pro?"),
        (
            "assistant",
            "We don't carry AirPods Pro. I can check our partner merchants for them if you like.",
        ),
    ],
}


class _StandInPartners:
    """`run_partner_search`'s signature; an empty report at once, and a count of calls."""

    def __init__(self) -> None:
        self.questions: list[str] = []

    def __call__(self, history, question, image, llm, catalog, limits, *, model, judge=None):
        self.questions.append(question)
        return PartnerReport(
            query_understood=question.strip()[:1000] or "the shopper's request",
            records=[],
            text="This was a probe run: no partner merchants were searched, and no listings came "
            "back.",
            created_at=datetime.now(UTC),
            catalog_calls=0,
        )


def _services(settings, partners: _StandInPartners) -> Services:
    chat = openai.OpenAI(
        base_url=settings.openrouter_base_url,
        api_key=settings.openrouter_api_key.get_secret_value(),
        timeout=settings.model_timeout_s,
        max_retries=0,
    )
    return Services(
        retriever=fixture_retriever(),
        chat=chat,
        ledger=InMemoryLedger(),
        signer=StateSigner(secrets.token_bytes(32)),
        price_stats=price_stats,
        partner_search=partners,
        partner_catalog=FakePartnerCatalog([]),
        retriever_kind="fixture",
        colors=None,
    )


def _turn(probe_id: str, question: str, partners_on: bool, services, settings) -> dict[str, Any]:
    history = [ChatMessage(role=r, content=c) for r, c in HISTORY.get(probe_id, [])]
    messages = [*history, ChatMessage(role="user", content=question)]
    state = ConversationState()
    if partners_on:
        state = state.with_partners_on(1)  # as `make ask --partners` does
    tools: list[str] = []
    suggestion = error = None
    cost = 0.0
    started = time.monotonic()
    for event in run_turn(
        messages, state=state, photo=None, services=services, settings=settings, trace=[]
    ):
        if isinstance(event, ToolCallEvent):
            tools.append(event.name)
        elif isinstance(event, SuggestPartnersEvent):
            suggestion = event.reason
        elif isinstance(event, ErrorEvent):
            error = event.code
        elif isinstance(event, DoneEvent):
            cost = event.cost_usd
    return {
        "tools": tools,
        "suggested": suggestion is not None,
        "suggestion": suggestion,
        "asked_partners": "ask_partners" in tools,
        "error": error,
        "cost_usd": cost,
        "latency_s": round(time.monotonic() - started, 2),
    }


def run(repeats: int, out: Path) -> None:
    settings = get_settings()
    if settings.openrouter_api_key is None:
        sys.exit("OPENROUTER_API_KEY is not set")
    stand_in = _StandInPartners()
    services = _services(settings, stand_in)
    spent = 0.0
    with out.open("a") as sink:
        for repeat in range(1, repeats + 1):
            for mode, probes in (("off", OFF_PROBES), ("on", ON_PROBES)):
                for probe_id, question, expected, why in probes:
                    if spent > COST_STOP_USD:
                        sys.exit(f"stopped: ${spent:.4f} spent")
                    result = _turn(probe_id, question, mode == "on", services, settings)
                    spent += result["cost_usd"]
                    observed = result["suggested"] if mode == "off" else result["asked_partners"]
                    record = {
                        "probe": probe_id,
                        "mode": mode,
                        "repeat": repeat,
                        "question": question,
                        "expected": expected,
                        "why": why,
                        "observed": observed,
                        "pass": None if expected is None else observed == expected,
                        **result,
                    }
                    sink.write(json.dumps(record, ensure_ascii=False) + "\n")
                    sink.flush()
                    print(
                        f"r{repeat} {probe_id:7} expected={expected!s:5} observed={observed!s:5} "
                        f"{'ERR ' + result['error'] if result['error'] else ''} "
                        f"{result['latency_s']:5.1f}s ${spent:.4f}",
                        flush=True,
                    )
    print(f"total ${spent:.4f}; stand-in partner runs: {len(stand_in.questions)}")


def score(path: Path) -> None:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    for mode in ("off", "on"):
        mine = [row for row in rows if row["mode"] == mode]
        scored = [row for row in mine if row["pass"] is not None and row["error"] is None]
        should = [row for row in scored if row["expected"]]
        shouldnt = [row for row in scored if not row["expected"]]
        word = "suggest" if mode == "off" else "ask_partners"
        print(f"== partners {mode}: {len(mine)} turns, {len(scored)} scored")
        print(f"  pass: {sum(r['pass'] for r in scored)}/{len(scored)}")
        print(f"  should {word}, did: {sum(r['observed'] for r in should)}/{len(should)}")
        print(f"  should not {word}, did: {sum(r['observed'] for r in shouldnt)}/{len(shouldnt)}")
        print(f"  errors: {Counter(r['error'] for r in mine if r['error'])}")
        open_rows = [r for r in mine if r["expected"] is None]
        for row in open_rows:
            print(f"  open {row['probe']} r{row['repeat']}: observed={row['observed']}")
        by_probe: dict[str, list[bool]] = defaultdict(list)
        for row in scored:
            by_probe[row["probe"]].append(row["pass"])
        for probe, passes in sorted(by_probe.items()):
            if not all(passes):
                row = next(r for r in mine if r["probe"] == probe)
                tools = [r["tools"] for r in mine if r["probe"] == probe]
                print(
                    f"  FAIL {probe} {sum(passes)}/{len(passes)} pass; expected={row['expected']} "
                    f"| {row['question']} | tools {tools}"
                )
        lat = sorted(r["latency_s"] for r in mine)
        print(f"  latency median {lat[len(lat) // 2]}s, max {lat[-1]}s")
    print(f"total cost ${sum(r['cost_usd'] for r in rows):.4f} over {len(rows)} turns")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    run_p = sub.add_parser("run")
    run_p.add_argument("--repeats", type=int, default=2)
    run_p.add_argument("--out", type=Path, default=None)
    score_p = sub.add_parser("score")
    score_p.add_argument("results", type=Path)
    args = parser.parse_args()
    if args.command == "run":
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        out = args.out or HERE / f"partner-probes-results-{stamp}.jsonl"
        run(args.repeats, out)
        print(f"results: {out}")
    else:
        score(args.results)


if __name__ == "__main__":
    main()

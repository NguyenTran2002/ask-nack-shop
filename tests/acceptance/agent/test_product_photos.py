"""NACK sees the store products' photos, and the UI gets their cards on each tool result: one chat
turn through the loop on a scripted model, with a fake photo download (`nackshop.agent.photos`)."""

import base64
import io
import json
import threading
import time

import httpx
import openai
import pytest
from PIL import Image

from nackshop.agent.checks import NumberPool, check_answer, parse_answer
from nackshop.agent.loop import run_turn
from nackshop.agent.photos import PHOTOS_INTRO, PhotoUnavailable, ProductPhotos, refused_message
from nackshop.agent.prompts import PRODUCT_PHOTOS_SECTION, static_prompt
from nackshop.agent.state import ConversationState
from nackshop.agent.tools import MAX_RESULT_CARDS
from nackshop.contracts.cards import ProductCard
from nackshop.contracts.chat import ChatMessage
from nackshop.contracts.events import ToolResultEvent
from nackshop.contracts.pricing import PriceStats
from nackshop.testing import fixture_image, fixture_records
from nackshop.testing.llm import ScriptedReply
from nackshop.testing.services import fake_partner_search, make_kit, make_settings

QUESTION = "Do you have a skateboard helmet?"
RECORDS = {r.id: r for r in fixture_records("project-2020") + fixture_records("extended-2023")}
BY_URL = {r.main_image_url: r for r in RECORDS.values()}
TRIPLE_EIGHT = "The Triple Eight helmet is $33.81.\n<sources>B01MYTOKV8</sources>"


class FakeDownload:
    """The photo download: each fixture record's synthetic photo by its URL, or a failure for
    the IDs in `missing`. Records every URL asked for."""

    def __init__(self, missing: set[str] = frozenset()):
        self.missing = set(missing)
        self.urls: list[str] = []

    def __call__(self, url: str, timeout_s: float, max_bytes: int) -> bytes:
        self.urls.append(url)
        record = BY_URL[url]
        if record.id in self.missing:
            raise PhotoUnavailable("HTTP 404", permanent=True)
        return large(fixture_image(record.catalog, record.id))


def large(photo: bytes) -> bytes:
    """A fixture photo (64 px) at the 2020 catalog's 500 px, so the sizes show."""
    out = io.BytesIO()
    with Image.open(io.BytesIO(photo)) as image:
        image.convert("RGB").resize((500, 500)).save(out, format="JPEG")
    return out.getvalue()


def with_photos(kit, download: FakeDownload | None = None):
    download = download or FakeDownload()
    kit.services.product_photos = ProductPhotos(
        download,
        hosts=kit.settings.photo_hosts,
        sides={"listing": kit.settings.photo_listing_px, "thumb": kit.settings.photo_thumb_px},
        max_bytes=kit.settings.photo_max_bytes,
        cache_entries=kit.settings.photo_cache_entries,
    )
    return download


def run(kit, text=QUESTION, *, trace=None, state=None, photo=None) -> list:
    return list(
        run_turn(
            [ChatMessage(role="user", content=text)],
            state=state or ConversationState(),
            photo=photo,
            services=kit.services,
            settings=kit.settings,
            trace=trace,
        )
    )


def of(events, kind: str) -> list:
    return [e for e in events if e.type == kind]


def search(text: str = "skateboard helmet", **filters) -> tuple[str, dict]:
    return ("search", {"text": text, "filters": filters})


def photo_messages(request: dict) -> list[dict]:
    return [
        m
        for m in request["messages"]
        if m["role"] == "user"
        and isinstance(m["content"], list)
        and m["content"][0].get("text") == PHOTOS_INTRO
    ]


def labels(message: dict) -> list[str]:
    return [p["text"] for p in message["content"] if p["type"] == "text"][1:]


def images(message: dict) -> list[bytes]:
    return [
        base64.b64decode(p["image_url"]["url"].split(",", 1)[1])
        for p in message["content"]
        if p["type"] == "image_url"
    ]


def long_side(data: bytes) -> int:
    with Image.open(io.BytesIO(data)) as image:
        return max(image.size)


# --- photos reach the model ---------------------------------------------------------------------


def test_search_hits_come_as_thumbnails_after_the_tool_messages():
    kit = make_kit([ScriptedReply(tool_calls=[search()]), ScriptedReply(content=TRIPLE_EIGHT)])
    with_photos(kit)
    trace: list[dict] = []
    events = run(kit, trace=trace)
    ids = of(events, "tool_result")[0].product_ids
    second = kit.llm.requests[1]["messages"]
    tool_at = next(i for i, m in enumerate(second) if m["role"] == "tool")
    assert second[tool_at + 1] is second[-1]  # the photos follow the tool message, last
    [message] = photo_messages(kit.llm.requests[1])
    shown = ids[: kit.settings.photo_thumbs_per_search]
    assert labels(message) == [f"{pid} (search hit, small):" for pid in shown]
    assert all(long_side(photo) <= kit.settings.photo_thumb_px for photo in images(message))
    [record] = [r for r in trace if r["type"] == "product_photos"]
    assert record["product_ids"] == shown and record["missing"] == {"product_ids": []}
    assert record["unsent"] == {"product_ids": [pid for pid in ids if pid not in shown]}
    assert record["sizes"] == {"thumb": len(shown)} and record["bytes"] > 0
    assert of(events, "text")[0].delta.startswith("The Triple Eight helmet is $33.81")


def test_listings_read_come_large_and_are_not_sent_again():
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[search()]),
            ScriptedReply(tool_calls=[("get_products", {"ids": ["B01MYTOKV8", "B00M553N6G"]})]),
            ScriptedReply(tool_calls=[("get_products", {"ids": ["B01MYTOKV8"]})]),
            ScriptedReply(content=TRIPLE_EIGHT),
        ]
    )
    download = with_photos(kit)
    run(kit)
    last = kit.llm.requests[3]
    first, second = photo_messages(last)  # the third step read nothing new: no message
    assert labels(second) == ["B01MYTOKV8 (listing photo):", "B00M553N6G (listing photo):"]
    assert all(256 < long_side(p) <= kit.settings.photo_listing_px for p in images(second))
    assert len(photo_messages(kit.llm.requests[2])) == 2
    assert download.urls.count(RECORDS["B01MYTOKV8"].main_image_url) == 2  # thumb, then listing


def test_a_product_with_no_photo_is_labelled_and_the_turn_goes_on():
    kit = make_kit([ScriptedReply(tool_calls=[search()]), ScriptedReply(content=TRIPLE_EIGHT)])
    with_photos(kit, FakeDownload(missing={"B01MYTOKV8"}))
    trace: list[dict] = []
    events = run(kit, trace=trace)
    [message] = photo_messages(kit.llm.requests[1])
    assert "B01MYTOKV8: this listing has no photo." in labels(message)
    [record] = [r for r in trace if r["type"] == "product_photos"]
    assert record["missing"] == {"product_ids": ["B01MYTOKV8"]}
    assert "B01MYTOKV8" not in record["product_ids"]
    assert of(events, "done")


def test_no_photos_without_the_service_or_for_tools_that_show_no_listings():
    kit = make_kit([ScriptedReply(tool_calls=[search()]), ScriptedReply(content=TRIPLE_EIGHT)])
    run(kit)  # make_kit has no photo service
    assert photo_messages(kit.llm.requests[1]) == []

    calc = make_kit(
        [
            ScriptedReply(tool_calls=[("calculate", {"op": "sum", "values": [1, 2]})]),
            ScriptedReply(content="That is 3."),
        ]
    )
    with_photos(calc)
    run(calc, "What is 1 plus 2?")
    assert photo_messages(calc.llm.requests[1]) == []


def test_a_follow_up_turn_sends_no_earlier_photos():
    # The history is text only (the API is stateless): a later turn's first request carries no
    # product photo, only what its own tool steps add.
    kit = make_kit([ScriptedReply(content="Glad to help!")])
    with_photos(kit)
    list(
        run_turn(
            [
                ChatMessage(role="user", content=QUESTION),
                ChatMessage(role="assistant", content="We have one.", citations=["B01MYTOKV8"]),
                ChatMessage(role="user", content="thanks"),
            ],
            state=ConversationState(),
            photo=None,
            services=kit.services,
            settings=kit.settings,
        )
    )
    [request] = kit.llm.requests
    assert all(isinstance(m["content"], str) for m in request["messages"])


def test_the_shoppers_photo_stays_on_their_message_and_product_photos_come_after():
    shopper = fixture_image("project-2020", "B01MYTOKV8")
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("search", {"use_shopper_photo": True, "filters": {}})]),
            ScriptedReply(content=TRIPLE_EIGHT),
        ]
    )
    with_photos(kit)
    run(kit, "What is this?", photo=shopper)
    messages = kit.llm.requests[1]["messages"]
    assert messages[1]["role"] == "user" and messages[1]["content"][1]["type"] == "image_url"
    assert photo_messages(kit.llm.requests[1])[0] is messages[-1]


# --- a route that refuses the photos never fails the turn ---------------------------------------


class RefusesImages:
    """A chat client that refuses any request carrying a product photo message, else plays the
    scripted model."""

    def __init__(self, inner, status: int = 404):
        self.inner = inner
        self.status = status
        self.refused = 0
        self.chat = self
        self.completions = self

    def create(self, **kwargs):
        if any(
            isinstance(m.get("content"), list) and m["content"][0].get("text") == PHOTOS_INTRO
            for m in kwargs["messages"]
        ):
            self.refused += 1
            response = httpx.Response(self.status, request=httpx.Request("POST", "http://x"))
            error = openai.NotFoundError if self.status == 404 else openai.BadRequestError
            body = {"message": "Provider returned error", "metadata": {"provider_name": "Venice"}}
            raise error("Provider returned error", response=response, body=body)
        return self.inner.chat.completions.create(**kwargs)


@pytest.mark.parametrize("status", [404, 400])
def test_a_refused_photo_request_is_asked_again_without_photos(status):
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[search()]),
            ScriptedReply(tool_calls=[("get_products", {"ids": ["B01MYTOKV8"]})]),
            ScriptedReply(content=TRIPLE_EIGHT),
        ]
    )
    with_photos(kit)
    chat = RefusesImages(kit.services.chat, status)
    kit.services.chat = chat
    trace: list[dict] = []
    events = run(kit, trace=trace)
    assert of(events, "text")[0].delta.startswith("The Triple Eight") and of(events, "done")
    assert chat.refused == 1  # photos stay off for the rest of the turn
    assert all(photo_messages(r) == [] for r in kit.llm.requests)
    # Where the photos were, a note names their products as having none to see (I1), right
    # after the search's tool message; the later read adds nothing (already named).
    retry = kit.llm.requests[1]["messages"]
    hits = of(events, "tool_result")[0].product_ids
    tool_at = next(i for i, m in enumerate(retry) if m["role"] == "tool")
    assert retry[tool_at + 1] == refused_message(hits[: kit.settings.photo_thumbs_per_search])
    assert "couldn't send photos this turn" in retry[tool_at + 1]["content"]
    final = kit.llm.requests[2]["messages"]
    assert final[-1]["role"] == "tool"  # no photo message and no repeated note after the read
    dropped = [r for r in trace if r["type"] == "photos_dropped"]
    assert dropped == [
        {
            "type": "photos_dropped",
            "step": 1,
            "error": f"{type_name(status)} {status}",
            "provider": "Venice",
        }
    ]
    assert len([r for r in trace if r["type"] == "product_photos"]) == 1


def test_after_a_refusal_later_steps_name_their_products_as_without_photos():
    mothman = "B09X9XW42H"  # an extended-range plush: never a helmet search hit
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[search()]),
            ScriptedReply(tool_calls=[("get_products", {"ids": [mothman]})]),
            ScriptedReply(tool_calls=[search("longboard")]),
            ScriptedReply(content=TRIPLE_EIGHT),
        ]
    )
    with_photos(kit)
    kit.settings.photo_thumbs_per_search = 1  # the first search thumbs its top hit, names the rest
    chat = RefusesImages(kit.services.chat)
    kit.services.chat = chat
    events = run(kit)
    first_hits, _, later_hits = (e.product_ids for e in of(events, "tool_result"))
    assert chat.refused == 1 and mothman not in first_hits
    retry = kit.llm.requests[1]["messages"]
    # The replaced message names every product it covered: the photo and the limit note's.
    assert retry[-1] == refused_message(first_hits)
    assert kit.llm.requests[2]["messages"][-1] == refused_message([mothman])
    named = [pid for pid in later_hits if pid not in first_hits and pid != mothman]
    if named:
        assert kit.llm.requests[3]["messages"][-1] == refused_message(named)
    else:
        assert kit.llm.requests[3]["messages"][-1]["role"] == "tool"


def test_products_past_the_photo_limit_are_named_in_the_step():
    kit = make_kit([ScriptedReply(tool_calls=[search()]), ScriptedReply(content=TRIPLE_EIGHT)])
    with_photos(kit)
    kit.settings.photo_thumbs_per_search = 2
    events = run(kit)
    hits = of(events, "tool_result")[0].product_ids
    [message] = photo_messages(kit.llm.requests[1])
    assert labels(message)[:2] == [f"{pid} (search hit, small):" for pid in hits[:2]]
    assert labels(message)[-1] == (
        f"No photo this step for {', '.join(hits[2:])}: past the store's photo limit for this turn."
    )


def test_the_prompt_describes_listing_photos_only_when_the_service_is_on():
    off = make_kit([ScriptedReply(content="Hi!")])
    run(off, "hello")
    system = off.llm.requests[0]["messages"][0]["content"]
    assert system == static_prompt(partners_on=False)
    assert "Listing photos" not in system and "listing photo" not in system
    assert "a small photo" not in system and "a larger photo" not in system

    on = make_kit([ScriptedReply(content="Hi!")])
    with_photos(on)
    run(on, "hello")
    system = on.llm.requests[0]["messages"][0]["content"]
    assert system == static_prompt(partners_on=False, photos=True)
    assert PRODUCT_PHOTOS_SECTION in system and "a small photo" in system


def test_the_retry_without_photos_waits_only_what_is_left_of_the_turn():
    # M3: a refusal after a long wait must not hand the retry a fresh full timeout.
    now = [0.0]

    class SlowRefusal(RefusesImages):
        def create(self, **kwargs):
            if photo_messages(kwargs):
                now[0] += 50.0  # the refused call took 50 s
            return super().create(**kwargs)

    kit = make_kit(
        [ScriptedReply(tool_calls=[search()]), ScriptedReply(content=TRIPLE_EIGHT)],
        settings=make_settings(turn_timeout_s=100.0, model_timeout_s=90.0),
    )
    with_photos(kit)
    kit.services.chat = SlowRefusal(kit.services.chat)
    list(
        run_turn(
            [ChatMessage(role="user", content=QUESTION)],
            state=ConversationState(),
            photo=None,
            services=kit.services,
            settings=kit.settings,
            clock=lambda: now[0],
        )
    )
    first, retry = kit.llm.requests
    assert first["timeout"] == 90.0 and retry["timeout"] == 50.0


def type_name(status: int) -> str:
    return "NotFoundError" if status == 404 else "BadRequestError"


def test_a_refusal_without_photos_still_ends_the_turn_with_an_error():
    kit = make_kit([ScriptedReply(content="Hi!")])
    with_photos(kit)
    chat = RefusesImages(kit.services.chat, 400)
    chat.inner = None  # every request is refused, photos or not

    def refuse(**kwargs):
        response = httpx.Response(400, request=httpx.Request("POST", "http://x"))
        raise openai.BadRequestError("bad", response=response, body=None)

    chat.create = refuse
    kit.services.chat = chat
    events = run(kit, "hello")
    assert [e.type for e in events] == ["error"]


# --- what a photo is evidence for ----------------------------------------------------------------


def test_a_visible_trait_from_a_photo_passes_and_a_figure_read_off_it_does_not():
    # The photos add nothing to the evidence: words (taller, red, rounded) are never checked, so a
    # trait a listing photo shows passes; a figure must still come from a listing's text.
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("get_products", {"ids": ["B01MYTOKV8", "B00M553N6G"]})]),
            ScriptedReply(
                content="In its photo the Triple Eight helmet is green with a rounded shell, and "
                "it looks taller than the other one. It is $33.81.\n<sources>B01MYTOKV8</sources>"
            ),
        ]
    )
    with_photos(kit)
    trace: list[dict] = []
    events = run(kit, trace=trace)
    assert len(kit.llm.requests) == 2 and not [r for r in trace if r["type"] == "repair"]
    assert "<unverified>" not in of(events, "text")[0].delta

    pool = NumberPool()
    pool.add_text(json.dumps({"price": {"low": 33.81, "high": 33.81}}))
    draft = parse_answer("Its box in the photo says 11.5 inches.\n<sources>B01MYTOKV8</sources>")
    result = check_answer(draft, pool, {"B01MYTOKV8": "project-2020"})
    assert [claim.raw for claim in result.unverified] == ["11.5"]


# --- cards on tool results ----------------------------------------------------------------------


def test_search_and_listing_results_carry_the_cards_the_citations_carry():
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[search()]),
            ScriptedReply(tool_calls=[("get_products", {"ids": ["B01MYTOKV8", "B0NOPE0000"]})]),
            ScriptedReply(content=TRIPLE_EIGHT),
        ]
    )
    events = run(kit)
    found, read = of(events, "tool_result")
    assert [c.product_id for c in found.cards] == found.product_ids and found.cards
    assert all(isinstance(c, ProductCard) and c.image_url for c in found.cards)
    assert [c.product_id for c in read.cards] == ["B01MYTOKV8"] == read.product_ids
    [citation] = of(events, "citation")
    assert read.cards[0] == citation.card  # one card, wherever it appears
    hit = next(c for c in found.cards if c.product_id == "B01MYTOKV8")
    assert hit == citation.card


def test_the_listings_price_stats_kept_carry_cards_in_its_order():
    kept = ["B00M553N6G", "B01MYTOKV8", "B0AAAAAAAA"]  # the last isn't in the catalogs

    def price_stats(req, retriever, llm, *, model):
        return PriceStats(
            basis="new",
            listed_year=2020,
            count=3,
            lowest=33.81,
            median=38.13,
            highest=40.0,
            kept_ids=kept,
            refused=None,
        )

    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("price_stats", {"product_id": "B01MYTOKV8"})]),
            ScriptedReply(content="It is the lowest of the comparable listings we carry."),
        ],
        price_stats=price_stats,
    )
    events = run(kit, "Is B01MYTOKV8 a good price?")
    [result] = of(events, "tool_result")
    assert result.product_ids == kept
    assert [c.product_id for c in result.cards] == kept[:2]
    model_read = json.loads(kit.llm.requests[1]["messages"][-1]["content"])
    assert "cards" not in model_read and model_read["kept_ids"] == kept  # unchanged for the model
    assert of(events, "citation") == []  # still not citable


def test_a_slow_card_read_never_costs_the_price_statistics(monkeypatch):
    # M4: the kept listings' cards are read after the job, with their own small bound.
    from nackshop.agent import tools as tools_module

    monkeypatch.setattr(tools_module, "KEPT_CARDS_TIMEOUT_S", 0.2)
    kept = ["B00M553N6G", "B01MYTOKV8", "B0AAAAAAAA"]

    def price_stats(req, retriever, llm, *, model):
        return PriceStats(
            basis="new",
            listed_year=2020,
            count=3,
            lowest=33.81,
            median=38.13,
            highest=40.0,
            kept_ids=kept,
            refused=None,
        )

    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("price_stats", {"product_id": "B01MYTOKV8"})]),
            ScriptedReply(content="It is the lowest of the comparable listings we carry."),
        ],
        price_stats=price_stats,
        settings=make_settings(tool_timeout_s=1.0),
    )
    release = threading.Event()
    real = kit.services.retriever.get_products

    def slow(ids):
        if ids == kept:
            release.wait(5)
        return real(ids)

    kit.services.retriever.get_products = slow
    started = time.monotonic()
    events = run(kit, "Is B01MYTOKV8 a good price?")
    release.set()
    assert time.monotonic() - started < 3
    [result] = of(events, "tool_result")
    assert result.summary == "3 comparable listings" and result.cards == []
    assert json.loads(kit.llm.requests[1]["messages"][-1]["content"])["lowest"] == 33.81


def test_cart_and_partner_results_carry_no_cards():
    kit = make_kit(
        [
            ScriptedReply(tool_calls=[("ask_partners", {"request": "a skateboard helmet"})]),
            ScriptedReply(tool_calls=[("cart_add", {"product_id": "B01MYTOKV8"})]),
            ScriptedReply(content="Added. The total is $33.81."),
        ],
        partner_search=fake_partner_search(),
    )
    events = run(kit, state=ConversationState().with_partners_on(1))
    partners, cart = of(events, "tool_result")
    assert partners.product_ids and partners.cards == []
    assert cart.product_ids == ["B01MYTOKV8"] and cart.cards == []


def test_a_full_search_result_stays_small():
    kit = make_kit(
        [ScriptedReply(tool_calls=[("search", {"text": "toy", "filters": {}, "k": 50})])]
    )
    kit.llm.replies.append(ScriptedReply(content="Here are some toys."))
    events = run(kit, "toys")
    [result] = of(events, "tool_result")
    assert len(result.cards) == len(result.product_ids) <= MAX_RESULT_CARDS
    size = len(result.model_dump_json())
    assert size < 600 * max(1, len(result.cards))  # about 0.3 to 0.6 KB a card


def test_a_tool_result_event_parses_with_and_without_cards():
    old = ToolResultEvent.model_validate(
        {"call_id": "c", "name": "search", "summary": "1 product found", "product_ids": ["A"]}
    )
    assert old.cards == []

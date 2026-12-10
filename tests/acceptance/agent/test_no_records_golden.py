"""A request that carries nothing reaches the model exactly as it did before carried tool results
(decision drafted as F77): four scripted turns, compared with a stored golden copy of the requests
HEAD 175b260 (the code before carrying) sent for them, prompts and messages byte for byte.

The scenarios use only what HEAD had: a single-turn photo question with listing photos, a
follow-up with history and partners on, the partner button with its follow-up, and a Checkout
press. Each request is kept whole except the SDK's `timeout` (a wait, never sent to the model);
an image is kept as the SHA-256 of its data URL, and each system prompt and set of tool specs
once, by its SHA-256.

Regenerate from the code before carrying (never from the current code, which would pin itself):

    git archive 175b260 src | tar -x -C /tmp/head
    PYTHONPATH=/tmp/head/src uv run python -m tests.acceptance.agent.test_no_records_golden

One exception so far: the checkout case alone was replaced on December 10 for the Checkout
note's edits (F87: the store's recommendation stays chosen; the invitation to
change names no other product; then F90, Checkout never asks before filling the cart when
several options were offered, edited once more after review), each time after checking that the
three chat cases and their
system prompts were byte-identical to the stored copy, and that the checkout requests differed
only in their system prompt, by that edit alone. A later change to a turn
note is handled the same way: replace only the case it reaches, never the chat cases.
"""

import hashlib
import io
import json
from pathlib import Path
from typing import Any

from PIL import Image

from nackshop.agent.loop import run_partner_button, run_turn
from nackshop.agent.photos import ProductPhotos
from nackshop.agent.state import ConversationState
from nackshop.contracts.chat import ChatMessage
from nackshop.testing import fixture_image, fixture_records
from nackshop.testing.llm import ScriptedReply
from nackshop.testing.services import fake_partner_search, make_kit

GOLDEN = Path(__file__).with_name("golden") / "no_records_requests.json"
HELMET = "B01MYTOKV8"
QUESTION = "Do you have a skateboard helmet like this one?"
RECORDS = {r.id: r for r in fixture_records("project-2020") + fixture_records("extended-2023")}
BY_URL = {r.main_image_url: r for r in RECORDS.values()}
ANSWER = f"The Triple Eight helmet is $33.81.\n<sources>{HELMET}</sources>"


def _download(url: str, timeout_s: float, max_bytes: int) -> bytes:
    record = BY_URL[url]
    out = io.BytesIO()
    with Image.open(io.BytesIO(fixture_image(record.catalog, record.id))) as image:
        image.convert("RGB").resize((500, 500)).save(out, format="JPEG")
    return out.getvalue()


def _kit(replies, **kwargs):
    kit = make_kit(replies, **kwargs)
    kit.services.product_photos = ProductPhotos(
        _download,
        hosts=kit.settings.photo_hosts,
        sides={"listing": kit.settings.photo_listing_px, "thumb": kit.settings.photo_thumb_px},
        max_bytes=kit.settings.photo_max_bytes,
        cache_entries=kit.settings.photo_cache_entries,
    )
    return kit


def _photo_question() -> list[dict]:
    kit = _kit(
        [
            ScriptedReply(tool_calls=[("search", {"text": "helmet", "use_shopper_photo": True})]),
            ScriptedReply(tool_calls=[("get_products", {"ids": [HELMET]})]),
            ScriptedReply(content=ANSWER),
        ]
    )
    photo = fixture_image("project-2020", HELMET)
    list(
        run_turn(
            [ChatMessage(role="user", content=QUESTION)],
            state=ConversationState(),
            photo=photo,
            services=kit.services,
            settings=kit.settings,
        )
    )
    return kit.llm.requests


def _history() -> list[ChatMessage]:
    return [
        ChatMessage(role="user", content=QUESTION),
        ChatMessage(
            role="assistant", content="The Triple Eight helmet is $33.81.", citations=[HELMET]
        ),
    ]


def _follow_up_with_partners_on() -> list[dict]:
    kit = _kit(
        [
            ScriptedReply(tool_calls=[("get_products", {"ids": [HELMET]})]),
            ScriptedReply(content=ANSWER),
        ],
        partner_search=fake_partner_search(),
    )
    list(
        run_turn(
            [*_history(), ChatMessage(role="user", content="How much is it again?")],
            state=ConversationState().with_partners_on(1),
            photo=None,
            services=kit.services,
            settings=kit.settings,
        )
    )
    return kit.llm.requests


def _partner_button() -> list[dict]:
    kit = _kit(
        [
            ScriptedReply(tool_calls=[("get_products", {"ids": [HELMET]})]),
            ScriptedReply(content=ANSWER),
        ],
        partner_search=fake_partner_search(),
    )
    list(
        run_partner_button(
            [*_history(), ChatMessage(role="user", content="", kind="partners")],
            state=ConversationState(),
            photo=None,
            services=kit.services,
            settings=kit.settings,
        )
    )
    return kit.llm.requests


def _checkout() -> list[dict]:
    kit = _kit(
        [
            ScriptedReply(tool_calls=[("cart_add", {"product_id": HELMET, "quantity": 1})]),
            ScriptedReply(content="The helmet is in your cart: the total is $33.81."),
        ]
    )
    list(
        run_turn(
            [*_history(), ChatMessage(role="user", content="", kind="checkout")],
            state=ConversationState(),
            photo=None,
            services=kit.services,
            settings=kit.settings,
        )
    )
    return kit.llm.requests


SCENARIOS = {
    "photo_question": _photo_question,
    "follow_up_partners_on": _follow_up_with_partners_on,
    "partner_button": _partner_button,
    "checkout": _checkout,
}


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def canonical() -> dict[str, Any]:
    """Every scenario's requests, as the golden keeps them (module docstring)."""
    prompts: dict[str, str] = {}
    tools: dict[str, Any] = {}

    def keep(value: Any) -> Any:
        if isinstance(value, dict):
            if isinstance(value.get("tools"), list):  # a request: its tool specs once, by hash
                specs = json.dumps(value["tools"], sort_keys=True)
                tools[_sha(specs)] = value["tools"]
                value = {**value, "tools": f"sha256:{_sha(specs)}"}
            if value.get("type") == "image_url":
                return {
                    "type": "image_url",
                    "image_url": {"sha256": _sha(value["image_url"]["url"])},
                }
            if value.get("role") == "system" and isinstance(value.get("content"), str):
                prompts[_sha(value["content"])] = value["content"]
                return {"role": "system", "content": f"sha256:{_sha(value['content'])}"}
            return {k: keep(v) for k, v in value.items() if k != "timeout"}
        if isinstance(value, list):
            return [keep(v) for v in value]
        return value

    scenarios = {name: keep(run()) for name, run in SCENARIOS.items()}
    return {"system_prompts": prompts, "tools": tools, "scenarios": scenarios}


def test_a_request_that_carries_nothing_is_what_head_sent():
    golden = json.loads(GOLDEN.read_text())
    now = json.loads(json.dumps(canonical()))
    assert now["system_prompts"] == golden["system_prompts"]
    assert now["tools"] == golden["tools"]
    for name, requests in golden["scenarios"].items():
        assert now["scenarios"][name] == requests, name
    assert set(now["scenarios"]) == set(golden["scenarios"])


if __name__ == "__main__":
    import nackshop

    GOLDEN.parent.mkdir(exist_ok=True)
    GOLDEN.write_text(json.dumps(canonical(), indent=1, sort_keys=True, ensure_ascii=False) + "\n")
    print(f"wrote {GOLDEN} from {Path(nackshop.__file__).parent}")

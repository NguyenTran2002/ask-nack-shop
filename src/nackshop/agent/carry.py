"""Carried tool results (decision drafted as F77): what a finished turn read goes with the next
requests, signed, and is re-fed to the model as real history, so a follow-up doesn't read again
what the conversation already read.

**Recording** (`TurnRecorder`). While a turn runs, each tool step is noted as the model saw it:
the assistant's tool calls (as the history repeats them), each result's text and what its numbers
count as, the step's photo message (product IDs and sizes, never image bytes) and the cards of the
products the results returned. At the end the loop signs the record (`StateSigner.sign_record`)
and sends it on the `state` event; the client keeps it with that turn's answer.

**Verifying** (`verified_records`, called by the API). A record comes back on its answer's
`ChatMessage.record`. Only the last `carried_turns` earlier turns count. A record that fails
verification, is too long, belongs to another conversation or repeats one already in the request
is dropped and logged, never trusted and never failing the turn; its numbers are never evidence.
Then the re-fed text is budgeted (`within_budget`): over `carried_text_chars` of results, call
arguments and narration, the oldest records drop out whole.

**Re-feeding** (`rebuild`, `apply`). Each verified record becomes messages put right before its
answer: per step, the assistant's tool calls, the tool messages in call order, then the photo
message, rebuilt server-side through `ProductPhotos` and its cache from the record's product IDs
and sizes (the URL is the record's own card's, which the server signed, and the fetcher still
allows only the catalog's image hosts). The shopper's earlier photos (the client keeps them; the
API decodes each like this turn's) go back on their questions. Every re-fed result counts as
evidence exactly like this turn's (`TurnEvidence.add_carried`).

**The image cap** (`RequestImages`, `drop_order`). A request that carries earlier images keeps at
most `request_image_cap` of them in all, or this turn's own count when that is more (F61 lets a
turn send the shopper's photo plus 30 product photos, and carrying never cuts those). Over the
cap, images go in this order: search thumbnails, oldest first, then listing photos, oldest first,
then, only if still over, the shopper's photos, oldest first; within each kind, earlier turns'
go before this turn's. It is applied before the turn's first call (earlier product photos it
would drop are never fetched) and again before each later call, as the turn's steps add photos.
A dropped photo keeps its label and says it is no longer attached. A request the route refuses
for its photos drops every earlier image too, as it drops this turn's (F61).

A request that carries nothing (no record, no earlier photo: every single-turn request, the e2e
eval's included) builds exactly the messages and prompt it built before carrying existed.

A carried cart result (`cart_add`, `cart_remove`, `cart_view`) stays in the history but is never
evidence: an earlier turn's cart total must not pass the checks once the cart has changed. This
turn's cart results and the signed state's cart are the cart's evidence. A carried `calculate` is
settled again against the evidence as it stands, as its own turn settled it: a calculation over
an earlier cart's figures no longer has them as inputs, so its result counts for nothing.

The recorder never fails a turn: a failure while noting a step is logged and the turn sends no
record.
"""

import base64
import json
import logging
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from nackshop.agent.photos import (
    _LABELS,
    LISTING_HAS_NONE,
    NO_PHOTO_LABEL,
    NOT_LOADED,
    NOT_LOADED_LABEL,
    PHOTOS_INTRO,
    Loaded,
    NoPhoto,
    PhotoRequest,
    PhotoSize,
    ProductPhotos,
)
from nackshop.agent.state import StateError, StateSigner
from nackshop.config import Settings
from nackshop.contracts.cards import ProductCard
from nackshop.contracts.chat import ChatMessage
from nackshop.contracts.records import (
    CarriedCall,
    CarriedEvidence,
    CarriedPhoto,
    CarriedPhotos,
    CarriedResult,
    CarriedStep,
    TurnRecord,
)

if TYPE_CHECKING:
    from nackshop.agent.evidence import TurnEvidence
    from nackshop.agent.tools import ToolCall, ToolOutcome

log = logging.getLogger(__name__)

# A re-fed photo message's note naming products that got no photo, said of that earlier turn
# (`photos.UNSENT_LIMIT` and `UNSENT_REFUSED` say "this turn").
CARRIED_UNSENT_LIMIT = "No photo for {ids} in that step: past the store's photo limit for its turn."
CARRIED_UNSENT_REFUSED = (
    "No listing photos for {ids}: the store couldn't send photos in that turn, so describe how "
    "these products look only from their listing's text."
)
# The cart tools: a carried result of one is never evidence (module docstring).
CART_TOOLS = frozenset({"cart_add", "cart_remove", "cart_view"})
# What replaces an image the cap (or a refused request) took out: its label stays before it.
PHOTO_DROPPED = "(this photo is no longer attached)"
SHOPPER_PHOTO_DROPPED = (
    "(The shopper sent a photo with this message; it is no longer attached, so you can't see it.)"
)


@dataclass(frozen=True)
class Carried:
    """What a request carries from earlier turns, verified: turn records by the index of the
    answer they belong to, and the shopper's earlier photos (normalized JPEG) by the index of
    the question they came with."""

    records: Mapping[int, TurnRecord] = field(default_factory=dict)
    photos: Mapping[int, bytes] = field(default_factory=dict)

    def __bool__(self) -> bool:
        return bool(self.records) or bool(self.photos)


NOTHING_CARRIED = Carried()


def window_start(messages: Sequence[ChatMessage], turns: int) -> int:
    """The index of the first message of the last `turns` earlier turns: every message before the
    last one belongs to an earlier turn, and each earlier turn starts with a user message. With
    `turns` 0, the last message's index (nothing earlier counts)."""
    last = len(messages) - 1
    if turns <= 0:
        return max(last, 0)
    seen = 0
    for index in range(last - 1, -1, -1):
        if messages[index].role == "user":
            seen += 1
            if seen == turns:
                return index
    return 0


def verified_records(
    messages: Sequence[ChatMessage],
    *,
    signer: StateSigner,
    settings: Settings,
    conversation_id: str,
) -> tuple[dict[int, TurnRecord], int]:
    """The verified records of the earlier answers in the window (`window_start`), by message
    index, and how many records were dropped (each logged: failed verification, too long, another
    conversation, outside the window, or a repeat of one already kept). Never raises. Carrying
    off: none, nothing dropped."""
    if not settings.carry_tool_results:
        return {}, 0
    start = window_start(messages, settings.carried_turns)
    records: dict[int, TurnRecord] = {}
    dropped = 0
    seen: set[str] = set()
    for index, message in enumerate(messages[:-1]):
        if message.role != "assistant" or message.record is None:
            continue
        if index < start:
            dropped += 1
            log.info("dropped a turn record outside the last %s turns", settings.carried_turns)
            continue
        if message.record in seen:  # one turn's record sent on more than one answer
            dropped += 1
            log.info("dropped a turn record already carried by an earlier answer")
            continue
        seen.add(message.record)
        try:
            records[index] = signer.verify_record(
                message.record,
                max_bytes=settings.max_record_bytes,
                conversation_id=conversation_id,
            )
        except StateError as error:
            dropped += 1
            log.warning("dropped a turn record that didn't verify: %s", error)
        except Exception:  # never fails the turn
            dropped += 1
            log.exception("dropped a turn record that couldn't be read")
    return records, dropped


def record_chars(record: TurnRecord) -> int:
    """The re-fed text of a record: its results, its call arguments and its narration."""
    return sum(
        len(step.content or "")
        + sum(len(call.arguments) for call in step.calls)
        + sum(len(result.content) for result in step.results)
        for step in record.steps
    )


def within_budget(carried: Carried, budget: int) -> tuple[Carried, int, int]:
    """`carried` with its oldest records dropped, whole, until their re-fed text is at most
    `budget` characters; the text kept and how many records were dropped. The photos stay (the
    image cap bounds them)."""
    sizes = {index: record_chars(record) for index, record in carried.records.items()}
    kept = dict(carried.records)
    total = sum(sizes.values())
    dropped = 0
    for index in sorted(sizes):
        if total <= budget:
            break
        total -= sizes[index]
        del kept[index]
        dropped += 1
    if not dropped:
        return carried, total, 0
    log.info("dropped the %s oldest turn records over the re-fed text budget", dropped)
    return Carried(records=kept, photos=carried.photos), total, dropped


# --- recording ----------------------------------------------------------------------------------


def evidence_kind(outcome: "ToolOutcome") -> CarriedEvidence:
    """What an outcome's numbers count as, as `TurnEvidence.add` counts them."""
    if outcome.is_error:
        return "none"
    if outcome.partner_report is not None:
        return "partner"
    return outcome.numbers


@dataclass
class _Step:
    assistant: dict
    results: list[CarriedResult] = field(default_factory=list)
    photos: CarriedPhotos | None = None
    photo_message: dict | None = None  # the convo message it came as (a refusal replaces it)
    photo_ids: list[str] = field(default_factory=list)  # every product that message covered
    image_parts: dict[int, int] = field(default_factory=dict)  # photo index -> its content part


class TurnRecorder:
    """Notes one turn's tool steps as the model saw them, for its record (module docstring).
    Never raises: a failure while noting is logged, and the turn then sends no record."""

    def __init__(self) -> None:
        self._steps: list[_Step] = []
        self._cards: dict[str, ProductCard] = {}
        self.broken = False

    def _failed(self) -> None:
        log.exception("the turn record could not note a step; the turn sends no record")
        self.broken = True

    def start_step(self, assistant: dict) -> None:
        """A tool step begins: `assistant` is its message as the history repeats it."""
        self._steps.append(_Step(assistant=assistant))

    def add_result(self, call: "ToolCall", outcome: "ToolOutcome") -> None:
        """One call's result, as it went into the conversation and the evidence."""
        if not self._steps or self.broken:
            return
        try:
            citable = {} if outcome.is_error else dict(outcome.citable)
            self._steps[-1].results.append(
                CarriedResult(
                    call_id=call.id,
                    name=call.name,
                    content=outcome.content,
                    evidence=evidence_kind(outcome),
                    citable=citable,
                )
            )
            if not outcome.is_error:
                self._cards.update(outcome.cards)
        except Exception:
            self._failed()

    def add_photos(
        self,
        message: dict,
        plan: Sequence[PhotoRequest],
        loaded: Sequence[Loaded],
        unsent: Sequence[str],
        *,
        refused: bool,
    ) -> None:
        """The step's photo message (`photo_message`'s inputs), the message itself, and where
        each photo's image sits in it (as `photo_message` lays it out)."""
        if not self._steps or self.broken:
            return
        try:
            photos = [
                CarriedPhoto(
                    product_id=request.product_id, size=request.size, status=_status(photo)
                )
                for request, photo in zip(plan, loaded, strict=True)
            ]
            step = self._steps[-1]
            step.photos = CarriedPhotos(photos=photos, unsent=list(unsent), refused=refused)
            step.photo_message = message
            step.photo_ids = [*(request.product_id for request in plan), *unsent]
            part = 1  # after PHOTOS_INTRO: a label, then the image when there is one
            for number, photo in enumerate(loaded):
                if isinstance(photo, bytes):
                    step.image_parts[number] = part + 1
                    part += 2
                else:
                    part += 1
        except Exception:
            self._failed()

    def build(self, conversation_id: str, convo: Sequence[dict]) -> TurnRecord | None:
        """The turn's record, or None when it ran no tool step or the recorder broke. A photo
        message the route's refusal replaced (it is no longer in `convo`) is recorded as the
        note that replaced it; a photo the image cap took out of its message during the turn is
        recorded as dropped, so the record says only what was still attached at the end."""
        if not self._steps or self.broken:
            return None
        present = {id(message) for message in convo}
        steps = []
        for step in self._steps:
            photos = step.photos
            if step.photo_message is not None and id(step.photo_message) not in present:
                photos = CarriedPhotos(unsent=list(step.photo_ids), refused=True)
            elif photos is not None and step.photo_message is not None:
                content = step.photo_message["content"]
                photos = photos.model_copy(
                    update={
                        "photos": [
                            photo.model_copy(update={"status": "dropped"})
                            if number in step.image_parts
                            and content[step.image_parts[number]].get("type") != "image_url"
                            else photo
                            for number, photo in enumerate(photos.photos)
                        ]
                    }
                )
            steps.append(
                CarriedStep(
                    content=step.assistant.get("content"),
                    calls=[
                        CarriedCall(
                            id=call["id"],
                            name=call["function"]["name"],
                            arguments=call["function"]["arguments"],
                        )
                        for call in step.assistant.get("tool_calls") or []
                    ],
                    results=step.results,
                    photos=photos,
                )
            )
        return TurnRecord(
            conversation_id=conversation_id, steps=steps, cards=list(self._cards.values())
        )


def _status(photo: Loaded) -> str:
    if isinstance(photo, bytes):
        return "sent"
    return "none" if photo.permanent else "not_loaded"


def record_token(
    recorder: TurnRecorder,
    conversation_id: str,
    convo: Sequence[dict],
    *,
    signer: StateSigner,
    settings: Settings,
    trace: list[dict],
) -> str | None:
    """The turn's signed record, or None: carrying off, no tool step, longer than
    `max_record_bytes` (its products are read again next turn), or a failure (logged; never the
    turn's)."""
    if not settings.carry_tool_results:
        return None
    try:
        record = recorder.build(conversation_id, convo)
        if record is None:
            return None
        token = signer.sign_record(record)
    except Exception:
        log.exception("the turn record could not be built")
        trace.append({"type": "record_error"})
        return None
    size = len(token.encode("ascii"))
    if size > settings.max_record_bytes:
        trace.append({"type": "record_too_large", "bytes": size, "steps": len(record.steps)})
        return None
    trace.append({"type": "record", "bytes": size, "steps": len(record.steps)})
    return token


# --- re-feeding ---------------------------------------------------------------------------------


@dataclass
class Rebuilt:
    """What `rebuild` made for `build_messages`: the re-fed messages before each earlier answer,
    the shopper's earlier photos, and how many earlier images were dropped before the turn's first
    call (never loaded)."""

    refed: dict[int, list[dict]] = field(default_factory=dict)
    earlier_photos: dict[int, bytes] = field(default_factory=dict)
    dropped: int = 0
    calls: set[str] = field(default_factory=set)


def rebuild(
    carried: Carried,
    product_photos: ProductPhotos | None,
    settings: Settings,
    *,
    own_images: int,
) -> Rebuilt:
    """The messages a request's carried records and photos become (module docstring). The cap
    is applied to the turn as it starts (`own_images`: this turn's shopper photo), in
    `drop_order`: a carried product photo it would drop is never loaded and reads as no longer
    attached; a shopper photo it would drop is attached and left to `RequestImages.fit`, which
    drops the same ones. With product photos off, a record's photo messages are left out (the
    prompt never mentions listing photos then). Never raises: a photo that can't be had reads as
    its label says."""
    rebuilt = Rebuilt(earlier_photos=dict(carried.photos))
    if not carried.records:
        return rebuilt
    # Every earlier image in conversation order, then this turn's shopper photo (if any).
    candidates: list[_Slot] = []
    for index in sorted({*carried.photos, *carried.records}):
        if index in carried.photos:
            candidates.append(_Slot(None, index, "shopper", False, len(candidates)))
        record = carried.records.get(index)
        if record is None or product_photos is None:
            continue
        for s, step in enumerate(record.steps):
            if step.photos is None or step.photos.refused:
                continue
            for p, photo in enumerate(step.photos.photos):
                if photo.status == "sent":
                    key = (index, s, p)
                    candidates.append(_Slot(None, key, photo.size, False, len(candidates)))
    candidates += [_Slot(None, -1, "shopper", True, len(candidates))] * own_images
    limit = max(settings.request_image_cap, own_images)
    gone = {id(slot) for slot in drop_order(candidates)[: max(0, len(candidates) - limit)]}
    keep = {slot.part for slot in candidates if slot.kind != "shopper" and id(slot) not in gone}
    to_load: dict[tuple[int, int, int], PhotoRequest] = {}
    for slot in candidates:
        if slot.kind != "shopper" and slot.part in keep:
            index, s, p = key = slot.part
            record = carried.records[index]
            photo = record.steps[s].photos.photos[p]
            card = next((c for c in record.cards if c.product_id == photo.product_id), None)
            to_load[key] = PhotoRequest(
                photo.product_id, card.image_url if card else None, photo.size
            )
    rebuilt.dropped = sum(1 for c in candidates if c.kind != "shopper" and c.part not in keep)
    loaded: dict[tuple[int, int, int], Loaded] = {}
    if to_load and product_photos is not None:
        keys = list(to_load)
        try:
            results = product_photos.load(
                [to_load[k] for k in keys], timeout_s=settings.photo_fetch_timeout_s
            )
        except Exception:  # never fails the turn
            log.exception("carried product photos could not be loaded")
            results = [NOT_LOADED] * len(keys)
        loaded = dict(zip(keys, results, strict=True))
    for index, record in sorted(carried.records.items()):
        messages: list[dict] = []
        for s, step in enumerate(record.steps):
            messages.append(_assistant(step))
            messages.extend(
                {"role": "tool", "tool_call_id": result.call_id, "content": result.content}
                for result in step.results
            )
            rebuilt.calls.update(call.id for call in step.calls)
            if step.photos is not None and product_photos is not None:
                message = _photo_message(
                    step.photos,
                    {p: loaded.get((index, s, p)) for p in range(len(step.photos.photos))},
                )
                if message is not None:
                    messages.append(message)
        rebuilt.refed[index] = messages
    return rebuilt


def _assistant(step: CarriedStep) -> dict:
    """A step's assistant message, exactly as the loop put it in its own turn's history."""
    return {
        "role": "assistant",
        "content": step.content,
        "tool_calls": [
            {
                "id": call.id,
                "type": "function",
                "function": {"name": call.name, "arguments": call.arguments},
            }
            for call in step.calls
        ],
    }


def _carried_note(product_ids: Sequence[str], *, refused: bool) -> str:
    """`unsent_note` as a re-fed message says it: of that earlier turn, never "this turn"."""
    return (CARRIED_UNSENT_REFUSED if refused else CARRIED_UNSENT_LIMIT).format(
        ids=", ".join(product_ids)
    )


def _photo_message(photos: CarriedPhotos, loaded: Mapping[int, Loaded | None]) -> dict | None:
    """A step's photo message as `photo_message` built it in its turn: each photo loaded again
    (`loaded[p]`; None: past the room, so no longer attached; a photo the cap dropped in its own
    turn reads the same), the labels it had, its note (said of that turn). After a refusal, the
    note that replaced it."""
    if not photos.photos:
        return (
            {"role": "user", "content": _carried_note(photos.unsent, refused=photos.refused)}
            if photos.unsent
            else None
        )
    parts: list[dict] = [{"type": "text", "text": PHOTOS_INTRO}]
    for p, photo in enumerate(photos.photos):
        status: Loaded | None
        if photo.status == "none":
            status = LISTING_HAS_NONE
        elif photo.status == "not_loaded":
            status = NOT_LOADED
        elif photo.status == "dropped":
            status = None
        else:
            status = loaded.get(p)
        if isinstance(status, NoPhoto):
            label = NO_PHOTO_LABEL if status.permanent else NOT_LOADED_LABEL
            parts.append({"type": "text", "text": label.format(product_id=photo.product_id)})
            continue
        parts.append(
            {"type": "text", "text": _LABELS[photo.size].format(product_id=photo.product_id)}
        )
        if status is None:
            parts.append({"type": "text", "text": PHOTO_DROPPED})
        else:
            parts.append({"type": "image_url", "image_url": {"url": _data_url(status)}})
    if photos.unsent:
        parts.append({"type": "text", "text": _carried_note(photos.unsent, refused=photos.refused)})
    return {"role": "user", "content": parts}


def _data_url(photo: bytes) -> str:
    return f"data:image/jpeg;base64,{base64.b64encode(photo).decode('ascii')}"


def add_to_evidence(evidence: "TurnEvidence", carried: Carried) -> None:
    """Every verified record's results into this turn's evidence, oldest first, each exactly as
    its own turn counted it (`TurnEvidence.add_carried`), except a cart result's numbers: the
    cart may have changed since, so only this turn's cart results and the signed state's cart
    count for its figures (its products stay citable with their cards). A calculation is settled
    again over the evidence as it stands (`_settled_again`), so one over an earlier cart's
    figures counts for nothing."""
    for _, record in sorted(carried.records.items()):
        cards = {card.product_id: card for card in record.cards}
        for step in record.steps:
            # As in its own turn (`tools._settle_calculations`), a step's calculations are settled
            # after its other results, which they may use.
            calculations = [r for r in step.results if r.name == "calculate"]
            for result in step.results:
                if result.name != "calculate":
                    kind = "none" if result.name in CART_TOOLS else result.evidence
                    evidence.add_carried(result.content, kind, result.citable, cards)
            for result in calculations:
                kind = result.evidence
                if kind != "none":
                    kind = _settled_again(evidence, result.content)
                evidence.add_carried(result.content, kind, result.citable, cards)


def _settled_again(evidence: "TurnEvidence", content: str) -> CarriedEvidence:
    """What a carried calculation counts as now: its `values` against the evidence built so far
    (the shopper's words, the signed state, and the carried results before it, cart results
    left out), as its own turn settled it (`TurnEvidence.input_support`). A result that can't be
    read counts for nothing."""
    try:
        values = json.loads(content).get("values")
        numbers = [float(value) for value in values]
    except (ValueError, TypeError, AttributeError):
        return "none"
    if not numbers or not all(math.isfinite(number) for number in numbers):
        return "none"
    return evidence.input_support(numbers)


# --- the image cap ------------------------------------------------------------------------------

ImageKind = Literal["thumb", "listing", "shopper"]
# Over the cap: thumbnails go first, then listing photos, then the shopper's photos.
_KIND_RANK: dict[str, int] = {"thumb": 0, "listing": 1, "shopper": 2}
_LABEL_SUFFIX: dict[PhotoSize, str] = {
    size: label.format(product_id="") for size, label in _LABELS.items()
}


@dataclass
class _Slot:
    """One image in a request: where it is (`message`, its content `part`), its kind, whether it
    is this turn's, and its place among the request's images (`position`, oldest first)."""

    message: dict | None
    part: object
    kind: str
    current: bool
    position: int


def drop_order(slots: Sequence[_Slot]) -> list[_Slot]:
    """The order the cap drops images in: thumbnails, then listing photos, then the shopper's
    photos; within each, earlier turns' before this turn's, oldest first."""
    return sorted(slots, key=lambda slot: (_KIND_RANK[slot.kind], slot.current, slot.position))


class RequestImages:
    """The images of a request that carries earlier turns, and the cap (module docstring).
    `turn_start` is the index in `convo` of this turn's message: images at or after it are this
    turn's. Holds the conversation list itself, so it sees the photos the turn's steps add."""

    def __init__(self, convo: list[dict], turn_start: int, cap: int) -> None:
        self._convo = convo
        self._turn_start = turn_start
        self._cap = cap

    def slots(self) -> list[_Slot]:
        """Every image part in the request, oldest first."""
        slots: list[_Slot] = []
        for at, message in enumerate(self._convo):
            content = message.get("content")
            if message.get("role") != "user" or not isinstance(content, list):
                continue
            products = bool(content) and content[0].get("text") == PHOTOS_INTRO
            for part, piece in enumerate(content):
                if piece.get("type") != "image_url":
                    continue
                kind: ImageKind = "shopper"
                if products:
                    label = content[part - 1].get("text", "") if part else ""
                    listing = label.endswith(_LABEL_SUFFIX["listing"])
                    kind = "listing" if listing else "thumb"
                slots.append(_Slot(message, part, kind, at >= self._turn_start, len(slots)))
        return slots

    @property
    def carried(self) -> int:
        """How many earlier turns' images are attached."""
        return sum(1 for slot in self.slots() if not slot.current)

    def fit(self) -> tuple[int, int]:
        """Drop images in `drop_order` until at most the cap stay (or this turn's own count,
        when that is more); how many it dropped, and how many of those were this turn's."""
        slots = self.slots()
        limit = max(self._cap, sum(slot.current for slot in slots))
        gone = drop_order(slots)[: max(0, len(slots) - limit)]
        for slot in gone:
            _drop(slot)
        return len(gone), sum(slot.current for slot in gone)

    def drop_carried(self) -> int:
        """Drop every earlier turn's image (a refused request); how many."""
        gone = [slot for slot in self.slots() if not slot.current]
        for slot in gone:
            _drop(slot)
        return len(gone)


def _drop(slot: _Slot) -> None:
    text = SHOPPER_PHOTO_DROPPED if slot.kind == "shopper" else PHOTO_DROPPED
    slot.message["content"][slot.part] = {"type": "text", "text": text}

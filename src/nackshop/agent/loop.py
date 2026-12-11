"""The main agent's loop (ARCHITECTURE.md 7.1): one chat turn, from the shopper's messages to the
checked answer, the signed state and the cost, as the contract's events (Section 8).

Each step calls the model through the turn's metered client. A reply with tool calls is a tool
step: the calls run (`run_tool_calls`) and their results go back to the model. A reply without
them is the final answer, checked in code (`check_answer`) before the shopper sees any of it: a
failed check earns a repair round (`answer_repairs`), and whatever still fails is flagged (a
figure, kept in `<unverified>` tags, F51) or dropped (`finalize`); an answer that still cites
nothing gets code's citations for the products it names clearly outside a rule-out, unless it ends
with an empty sources block (none on purpose). A rewrite that brings no answer keeps the draft it
was asked to fix.
The last step `max_steps` allows, or the first one past `turn_timeout_s`, offers no tools
(`tool_choice="none"`), so every turn ends with an answer; tool calls on that step are no answer
(`GAVE_UP_TEXT`). Each model call waits at most `model_timeout_s` or what is left of the turn,
whichever is less, but never under `MIN_MODEL_CALL_TIMEOUT_S`, so the forced final step can still
answer (the client never retries: OpenRouter's provider fallbacks do). A call that times out on
any other step is retried once as the forced final step, so a slow step doesn't throw away the
turn's paid tool work; a timeout on the forced final step is the turn's error.

After a tool step whose results showed store products, their main photos go to the model in one
`user` message after the step's tool messages (`_attach_photos`, `nackshop.agent.photos`), and
each `tool_result` event carries the cards of the store products it returned (`result_cards`). A
shown product that gets no photo is named in a note, so the model never assumes one. A request
carrying product photos that the route refuses is asked again without them, waiting only what is
left of the turn, with notes in their place and photos off for the rest of the turn (`_complete`),
so a photo never fails a turn.

What earlier turns read comes back with the request (`nackshop.agent.carry`, decision drafted
as F77): each verified turn record is re-fed as real history before its answer, with its photos
rebuilt, its results counted as evidence like this turn's, and the shopper's earlier photos on
their questions; over `request_image_cap` images (or this turn's own count, when more), search
thumbnails go first, then listing photos, then the shopper's photos, oldest first and earlier
turns' before this turn's within each (`RequestImages.fit`, before every model call). Each
successful turn that ran tools sends its own record on its `state` event (the partner button
sends its follow-up's).

A `<suggest_partners>` suggestion reaches the shopper only while partners are off and partner
search is wired up (`Services.partners_wired`): otherwise the button would only be refused, so the
suggestion is dropped before the checks, like one made with partners on.

A turn's kind is its last message's: a typed turn, or a pressed Checkout (its turn note comes
from `build_messages`; the turn is otherwise the same). A turn ending with the Partners press is
the partner follow-up: no `ask_partners` and no cart tools (`FOLLOWUP_EXCLUDED_TOOLS`), at most
`followup_max_steps` steps.

A typed turn starts with the first read (`nackshop.agent.intake`, F96 and F97), when
`Services.first_reader` is set: the intake and the guard read the shopper's words and this turn's
photo, on the turn's meter and inside its deadline, before anything else runs. An attack stops the
conversation: a `stopped` event with the fixed notice (`STOPPED_TEXT`), the state signed with
`locked` on, and `done`; no model answers. A message the guard found safe gets the intake's note
at the end of the system prompt (a turn without a photo gets the text-only note). Either call
failing never fails the turn: a failed intake leaves no note, and a failed guard leaves the turn
unscreened and without a note, exactly as before the first read existed. A state already locked
when a turn starts gets the same three events and nothing else (the API refuses one first).
Checkout and Partners presses bring no new words: no first read.

`run_partner_button` is the partner button's turn (7.4, spec 5.3): it turns partners on, runs one
partner search for the shopper's last typed question (bounded like `ask_partners`, by
`partner_timeout_s`), sends the report, then runs the follow-up on the same meter and within the
same deadline, so NACK compares the offers with the store's in a few checked sentences. A
follow-up that fails or gives up becomes a fixed sentence (`FOLLOWUP_FALLBACK_TEXT`, or
`FOLLOWUP_NOTHING_FOUND_TEXT` after a report with no offers): the report and the new state still
arrive, so a paid search is never lost.

All event emission lives here. A stream never raises: a failure is one `ErrorEvent`, with no
`done`. A client disconnect closes the generator (`GeneratorExit`), which ends it silently.

The trace (`trace`, one list per turn) records what happened, never the messages or the prompt.
Every list of IDs in it sits under a key the API's redaction keeps (`call_id`, `product_ids`,
`partner_ids`, `ids` inside tool arguments). The first read's record keeps its verdict, the
technique, the photo class, its time and its failures' type names: never the guard's evidence or
the intake's fields, which hold the shopper's words.
"""

import json
import logging
import re
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import replace
from functools import partial
from typing import Any
from uuid import uuid4

import openai
from openai.types.chat import ChatCompletion, ChatCompletionMessage
from pydantic import ValidationError

from nackshop.agent.carry import (
    NOTHING_CARRIED,
    Carried,
    Rebuilt,
    RequestImages,
    TurnRecorder,
    add_to_evidence,
    rebuild,
    record_token,
    within_budget,
)
from nackshop.agent.checks import DraftAnswer, check_answer, finalize, parse_answer, repair_note
from nackshop.agent.evidence import TurnEvidence
from nackshop.agent.intake import STOPPED_TEXT, FirstRead, render_note
from nackshop.agent.partners import run_partners
from nackshop.agent.photos import NoPhoto, TurnPhotos, photo_message, refused_message
from nackshop.agent.prompts import build_messages, history_for_partners
from nackshop.agent.services import Services
from nackshop.agent.state import ConversationState
from nackshop.agent.tools import (
    PARTNER_SEARCH_LABEL,
    JobTimedOut,
    ToolCall,
    ToolOutcome,
    TurnContext,
    error_outcome,
    parse_arguments,
    partner_timeout_s,
    result_cards,
    run_bounded,
    run_tool_calls,
    step_label,
    tool_specs,
)
from nackshop.config import Settings
from nackshop.contracts.chat import ChatMessage
from nackshop.contracts.events import (
    CartEvent,
    DoneEvent,
    ErrorEvent,
    Event,
    PartnerReportEvent,
    StateEvent,
    StepEvent,
    StoppedEvent,
    SuggestPartnersEvent,
    TextEvent,
    ToolCallEvent,
    ToolResultEvent,
)
from nackshop.contracts.tools import FacetsToolInput, SearchToolInput
from nackshop.ledger.metered import MeteredChatClient

log = logging.getLogger(__name__)

INTERNAL_ERROR = "Something went wrong while answering. Please try again."
GAVE_UP_TEXT = (
    "I couldn't finish looking into that. Could you ask again, maybe a bit more specifically?"
)
PARTNER_LIMIT_TEXT = (
    "This conversation has reached its limit of partner searches. Start a new conversation to "
    "search partners again."
)
PARTNER_TIMEOUT_TEXT = "Partner search took too long. Please try again."
REPAIR_LABEL = "Double-checking the numbers and sources"
# The tools that search the store: a search that ran and failed leaves part of it unsearched (F44).
_STORE_SEARCHES = frozenset({"search", "facets"})
REPAIR_PREFIX = "Store check, not from the shopper: "
PHOTO_ONLY_QUESTION = "Find products like the one in the shopper's photo."
# The partner follow-up compares and explains: it never searches partners again or changes the
# cart, so it cannot change the state the partner button signs.
FOLLOWUP_EXCLUDED_TOOLS = frozenset({"ask_partners", "cart_add", "cart_remove", "cart_view"})
# What the shopper reads after the report when the follow-up fails or gives up: the first after a
# report with offers, the second after one with none (neither names a screen position, since the
# offers open beside the chat or full-screen).
FOLLOWUP_FALLBACK_TEXT = (
    "I found these offers at partner merchants. Ask me to compare them with what we carry."
)
FOLLOWUP_NOTHING_FOUND_TEXT = "Partner merchants had nothing matching this right now."
# The follow-up gets what is left of `turn_timeout_s` after the partner search, but never less.
FOLLOWUP_MIN_TIMEOUT_S = 30.0
# The shortest wait a model call gets, even past the turn's deadline (the forced final step).
MIN_MODEL_CALL_TIMEOUT_S = 30.0

_RAW_ARGUMENTS_CHARS = 500


def run_turn(
    messages: Sequence[ChatMessage],
    *,
    state: ConversationState,
    photo: bytes | None,
    services: Services,
    settings: Settings,
    trace_id: str | None = None,
    trace: list[dict] | None = None,
    clock: Callable[[], float] = time.monotonic,
    llm: MeteredChatClient | None = None,
    gave_up_text: str = GAVE_UP_TEXT,
    timeout_s: float | None = None,
    carried: Carried = NOTHING_CARRIED,
) -> Iterator[Event]:
    """One chat turn's events: for each tool call a `step` and a `tool_call`, then its
    `tool_result` (and a `partner_report` after an `ask_partners` result, a `cart` after a cart
    call that changed the cart); a `step` before a repair round; then the checked answer as one
    `text`, its `citation`s and any `suggest_partners`; then `state` and `done`. Any failure ends
    the stream with one `error`. A stopped turn (an attack, or a state already locked) is
    `stopped`, `state` (locked, no record) and `done` alone (module docstring).

    `llm` is the metered client to answer on (default: a fresh `services.turn_client`, with its
    own meter); `gave_up_text` is the answer when the model brings none (module docstring);
    `timeout_s` replaces `turn_timeout_s` as the turn's deadline, counted from its start, which
    also bounds each model call's wait (module docstring). A turn
    ending with the Partners press is the partner follow-up: the tools less
    `FOLLOWUP_EXCLUDED_TOOLS`, capped at `followup_max_steps`. `carried`: the verified records and
    photos of earlier turns (`nackshop.agent.carry`; the API's `verified_records`), re-fed
    before their answers; the `state` event carries this turn's own record."""
    trace_id = trace_id or uuid4().hex
    records: list[dict] = trace if trace is not None else []
    step: int | None = None
    try:
        kind = messages[-1].kind if messages else "text"
        records.append({"type": "turn", "kind": kind})
        followup = kind == "partners"
        if llm is None:
            llm = services.turn_client(settings, trace_id)
        if state.locked:  # a stopped conversation (the API refuses one first): nothing runs
            records.append({"type": "locked"})
            yield from _stopped(state, services, llm, trace_id)
            return
        # The turn's deadline counts from here, so the first read and fetching carried photos
        # are inside it.
        started = clock()
        intake_note: str | None = None
        if kind == "text" and messages and services.first_reader is not None:
            first = services.first_reader.read(llm, settings, messages[-1].content, photo)
            records.append(_first_read_record(first))
            if first.guard is not None and first.guard.attack:
                yield from _stopped(state, services, llm, trace_id)
                return
            # A note only on a message the guard screened: unscreened (the guard failed), the
            # turn runs exactly as before the first read existed.
            if first.notes is not None and first.guard is not None:
                # No photo this turn: the text-only note, whatever photo class the intake saw.
                notes = first.notes if photo else replace(first.notes, photo="none")
                intake_note = render_note(notes)
        if not settings.carry_tool_results:
            carried = NOTHING_CARRIED
        carried_chars = over_budget = 0
        if carried:  # the re-fed text's budget: the oldest records drop out whole
            carried, carried_chars, over_budget = within_budget(
                carried, settings.carried_text_chars
            )
        own_images = 1 if photo else 0  # this turn's shopper photo; its product photos follow
        rebuilt = (
            rebuild(carried, services.product_photos, settings, own_images=own_images)
            if carried
            else Rebuilt()
        )
        convo = build_messages(
            messages,
            state,
            photo,
            product_photos=services.product_photos is not None,
            refed=rebuilt.refed,
            earlier_photos=rebuilt.earlier_photos,
            intake_note=intake_note,
        )
        # The cap watches a request that carries earlier turns; one that carries nothing is as
        # before (F61 bounds this turn's own photos).
        images = (
            RequestImages(convo, len(convo) - 1, settings.request_image_cap) if carried else None
        )
        capped = images.fit() if images is not None else (0, 0)  # rebuild's own cut, applied
        evidence = TurnEvidence(
            shopper_texts=[m.content for m in messages if m.role == "user"],
            partner_reports=[signed.report for signed in state.partner_reports],
            cart=state.cart,
        )
        if carried:
            add_to_evidence(evidence, carried)
        if carried or over_budget:
            records.append(
                {
                    "type": "carried",
                    "answers": len(carried.records),
                    "steps": sum(len(r.steps) for r in carried.records.values()),
                    "shopper_photos": len(carried.photos),
                    "photos_attached": images.carried if images else 0,  # after the cap
                    "photos_not_loaded": rebuilt.dropped,
                    "photos_capped": capped[0],
                    "carried_chars": carried_chars,
                    "records_over_budget": over_budget,
                }
            )
        recorder = TurnRecorder()
        history = history_for_partners(messages, last_is_this_turn=True)
        excluded = FOLLOWUP_EXCLUDED_TOOLS if followup else frozenset()
        tools = tool_specs(partners_on=state.partners_on, exclude=excluded)
        offered = frozenset(spec["function"]["name"] for spec in tools) if followup else None
        ctx = TurnContext(
            services, settings, llm, photo, history=history, state=state, offered=offered
        )
        max_steps = settings.followup_max_steps if followup else settings.max_steps
        deadline_s = settings.turn_timeout_s if timeout_s is None else timeout_s
        repairs_left = settings.answer_repairs
        sent_back: DraftAnswer | None = None  # the draft the last repair round sent back
        seen_ids: set[str] = set(rebuilt.calls)  # a new call never reuses a carried call's ID
        unsearched: set[str] = set()  # catalogs a search failed on, with no later success (F44)
        suggestable = not ctx.state.partners_on and services.partners_wired
        photos = TurnPhotos(settings, enabled=services.product_photos is not None)
        for step in range(max_steps):
            elapsed = clock() - started
            last = step == max_steps - 1 or elapsed >= deadline_s
            wait_s = _call_timeout(settings, deadline_s - elapsed)
            # Over the cap: thumbnails first, then listing photos, then the shopper's photos.
            if images is not None and (dropped := images.fit())[0]:
                records.append(
                    {
                        "type": "photos_capped",
                        "step": step,
                        "count": dropped[0],
                        "this_turn": dropped[1],
                    }
                )
            # A retry waits what is left of the turn when it starts (`_left`), never a fresh wait.
            left = partial(_left, settings, clock, started, deadline_s)
            ask = partial(
                _complete, llm, settings, convo, tools, photos, records, step, left, images
            )
            try:
                completion = ask(last, wait_s)
            except openai.APITimeoutError:
                if last:
                    raise
                log.warning("turn %s: step %s timed out; it becomes the final step", trace_id, step)
                records.append({"type": "model_timeout", "step": step, "timeout_s": wait_s})
                last = True
                completion = ask(last, left())
            choice = completion.choices[0]
            message = choice.message
            calls = _tool_calls(message, step, seen_ids)
            records.append(_model_call_record(step, completion, calls, llm))

            if calls and not last:  # a tool step
                if choice.finish_reason == "length":
                    log.warning("turn %s: a tool call was cut off at max_tokens", trace_id)
                    records.append(
                        {"type": "error", "step": step, "error": "tool call cut off at max_tokens"}
                    )
                    yield ErrorEvent(code="internal", message=INTERNAL_ERROR)
                    return
                yield from _tool_step(
                    message,
                    calls,
                    ctx,
                    evidence,
                    step,
                    convo,
                    records,
                    unsearched,
                    photos,
                    recorder,
                )
                continue

            # The final answer: a reply without tool calls, or any reply on the forced-final step.
            draft = None if calls else _draft(message.content, suggestable=suggestable)
            fallback = draft is None and sent_back is not None
            if fallback:  # the rewrite brought no answer: the draft sent back is finalized
                records.append({"type": "repair_fallback", "step": step})
                draft = sent_back
            if draft is None:
                draft = DraftAnswer(text=gave_up_text, cited=[], suggest_reason=None)
            result = check_answer(
                draft,
                evidence.pool,
                evidence.citable,
                search_failed=bool(unsearched),
                partners_suggestable=suggestable,
                shopper_text=next((m.content for m in reversed(messages) if m.role == "user"), ""),
                observed=evidence.cards,
                in_cart=evidence.in_cart,
            )
            if not result.ok and repairs_left > 0 and not last and not fallback:
                repairs_left -= 1
                sent_back = draft
                records.append(
                    {
                        "type": "repair",
                        "step": step,
                        "claims": [claim.raw for claim in result.unverified],
                        "product_ids": result.bad_citations,
                        "absence_after_failed_search": result.absence_after_failed_search,
                        "partner_prose_without_tag": result.partner_prose_without_tag,
                        "uncited": {"product_ids": result.uncited},
                    }
                )
                yield StepEvent(label=REPAIR_LABEL)
                convo.append({"role": "assistant", "content": message.content or ""})
                note = repair_note(result, evidence.cards)
                convo.append({"role": "user", "content": REPAIR_PREFIX + note})
                continue
            final = finalize(
                draft,
                result,
                evidence.citable,
                partners_on=ctx.state.partners_on,
                cards=evidence.cards,
            )
            if final.flagged:  # the figures the shopper sees flagged, as written
                records.append({"type": "unverified", "claims": final.flagged})
            if final.dropped:
                records.append({"type": "dropped_citation", "product_ids": final.dropped})
            if final.attached:  # cited by code: the answer named them but cited nothing
                records.append({"type": "attached_citation", "product_ids": final.attached})
            yield TextEvent(delta=final.text)
            yield from final.citations
            if final.suggest is not None:
                yield SuggestPartnersEvent(reason=final.suggest.reason)
            break
        else:  # not reachable: the last step (max_steps >= 1) always answers
            raise RuntimeError("the turn ended without an answer")

        record = record_token(
            recorder,
            ctx.state.conversation_id,
            convo,
            signer=services.signer,
            settings=settings,
            trace=records,
        )
        yield StateEvent(state=services.signer.sign_state(ctx.state), record=record)
        yield DoneEvent(cost_usd=llm.meter.cost_usd, trace_id=trace_id)
    except Exception as error:
        log.exception("turn %s failed at step %s", trace_id, step)
        records.append({"type": "error", "step": step, "error": type(error).__name__})
        yield ErrorEvent(code="internal", message=INTERNAL_ERROR)


def run_partner_button(
    messages: Sequence[ChatMessage],
    *,
    state: ConversationState,
    photo: bytes | None,
    services: Services,
    settings: Settings,
    trace_id: str | None = None,
    trace: list[dict] | None = None,
    clock: Callable[[], float] = time.monotonic,
    carried: Carried = NOTHING_CARRIED,
) -> Iterator[Event]:
    """The partner button's events: a `step`, the `partner_report`, then the follow-up's events
    (its tool steps, one `text` and its `citation`s), then the `state` (partners on, with the
    report) and `done`, whose cost covers the search and the follow-up (one meter).

    The messages end with the Partners press. The search is for the last typed user message; a
    blank one, or none, searches for the photo (`PHOTO_ONLY_QUESTION`; the API admits that only
    with a photo). The subagent reads the whole conversation before the press, the store's answer
    to that message included (F89). A state that the report would push past `max_state_bytes`
    ends the stream with one `partner_limit` error; a search still running after
    `partner_timeout_s`, with one
    `unavailable` error (`PARTNER_TIMEOUT_TEXT`); any other failure before the report, with one
    internal error. None of them sends a state: the conversation's state is unchanged.

    The follow-up shares the request's deadline: it gets what is left of `turn_timeout_s`, counted
    from this turn's start, but at least `FOLLOWUP_MIN_TIMEOUT_S`. One that fails or gives up
    sends a fixed sentence instead (`FOLLOWUP_FALLBACK_TEXT`, or `FOLLOWUP_NOTHING_FOUND_TEXT`
    when the report has no offers), then the state. The follow-up re-feeds `carried` like any turn,
    and the `state` event carries its record (the report itself rides in the signed state, which
    every later turn's prompt lists).

    A state already locked gets `stopped`, the state and `done` alone, with no search (the API
    refuses one first)."""
    started = clock()
    trace_id = trace_id or uuid4().hex
    records: list[dict] = trace if trace is not None else []
    try:
        if state.locked:  # a stopped conversation: no partner search, no follow-up
            records.append({"type": "locked"})
            yield from _stopped(state, services, services.turn_client(settings, trace_id), trace_id)
            return
        if not messages or messages[-1].kind != "partners":
            raise ValueError("the partner button's messages end with the Partners press")
        typed = [i for i, m in enumerate(messages) if m.role == "user" and m.kind == "text"]
        at = typed[-1] if typed else len(messages) - 1  # with no typed message: the (empty) press
        question = messages[at].content.strip() or PHOTO_ONLY_QUESTION
        # Everything before the press (F89): the question and the store's answer to it too, so
        # the subagent reads what the store identified and recommended. A blank question there is
        # the photo-only message whose photo goes with the search.
        history = history_for_partners(messages[:-1], question_at=at)
        # Every user message counts, the press included (partners_on_at).
        user_messages = sum(1 for message in messages if message.role == "user")
        llm = services.turn_client(settings, trace_id)
        yield StepEvent(label=PARTNER_SEARCH_LABEL)
        search = partial(
            run_partners,
            question,
            history,
            photo,
            services,
            llm,
            settings,
            purpose="partner_button",
        )
        try:
            signed = run_bounded(search, partner_timeout_s(settings), name="partner-button")
        except JobTimedOut:
            log.warning("partner button %s: the partner search took too long", trace_id)
            records.append({"type": "error", "error": "partner_search_timeout"})
            yield ErrorEvent(code="unavailable", message=PARTNER_TIMEOUT_TEXT)
            return
        new_state = state.with_partners_on(user_messages).with_report(signed)
        token = services.signer.sign_state(new_state)
        size = len(token.encode())
        if size > settings.max_state_bytes:
            records.append(
                {
                    "type": "state_full",
                    "bytes": size,
                    "partner_ids": [record.partner_id for record in signed.report.records],
                }
            )
            yield ErrorEvent(code="partner_limit", message=PARTNER_LIMIT_TEXT)
            return
        yield PartnerReportEvent(report=signed)
        found = any(record.offers for record in signed.report.records)
        left_s = settings.turn_timeout_s - (clock() - started)
        followup_record: list[str] = []
        yield from _follow_up(
            messages,
            new_state,
            services,
            settings,
            llm,
            trace_id,
            records,
            fallback=FOLLOWUP_FALLBACK_TEXT if found else FOLLOWUP_NOTHING_FOUND_TEXT,
            timeout_s=max(FOLLOWUP_MIN_TIMEOUT_S, left_s),
            clock=clock,
            carried=carried,
            record_out=followup_record,
        )
        # The follow-up offers no tool that changes the state: the turn's state is `new_state`.
        yield StateEvent(state=token, record=followup_record[0] if followup_record else None)
        yield DoneEvent(cost_usd=llm.meter.cost_usd, trace_id=trace_id)
    except Exception as error:
        log.exception("partner button %s failed", trace_id)
        records.append({"type": "error", "error": type(error).__name__})
        yield ErrorEvent(code="internal", message=INTERNAL_ERROR)


# --- helpers -----------------------------------------------------------------------------------


def _stopped(
    state: ConversationState, services: Services, llm: MeteredChatClient, trace_id: str
) -> Iterator[Event]:
    """A stopped turn's events: the fixed notice, the state signed with `locked` on (no record:
    the turn ran no tools), and `done` with what the turn spent (the first read, or nothing)."""
    yield StoppedEvent(message=STOPPED_TEXT)
    locked = state.model_copy(update={"locked": True})
    yield StateEvent(state=services.signer.sign_state(locked))
    yield DoneEvent(cost_usd=llm.meter.cost_usd, trace_id=trace_id)


def _first_read_record(first: FirstRead) -> dict:
    """The first read as the trace keeps it: verdicts, the technique, the photo class, the time
    and the failures' type names. Never the guard's evidence or the intake's fields: they hold
    the shopper's words."""
    notes, guard = first.notes, first.guard
    return {
        "type": "first_read",
        "seconds": round(first.seconds, 2),
        "photo": notes.photo if notes else None,
        "guard": "failed" if guard is None else "attack" if guard.attack else "safe",
        "technique": guard.technique if guard else None,
        "intake": "failed" if notes is None else "ok",
        "intake_error": first.intake_error,
        "guard_error": first.guard_error,
    }


def _follow_up(
    messages: Sequence[ChatMessage],
    state: ConversationState,
    services: Services,
    settings: Settings,
    llm: MeteredChatClient,
    trace_id: str,
    records: list[dict],
    *,
    fallback: str,
    timeout_s: float,
    clock: Callable[[], float],
    carried: Carried = NOTHING_CARRIED,
    record_out: list[str] | None = None,
) -> Iterator[Event]:
    """The partner follow-up's events for the shopper: a `run_turn` on `state` (which holds the
    new report) with no photo and a deadline of `timeout_s`, metered as `partner_followup` on
    `llm`'s meter, its trace in `records`, re-feeding `carried`. Its `state` and `done` are
    dropped (the button sends its own); the record its `state` carried goes into `record_out`.
    When it gives up, its answer is `fallback`; its `error` becomes a `followup_error` record and
    `fallback`, unless its answer already went out."""
    answered = False
    for event in run_turn(
        messages,
        state=state,
        photo=None,
        services=services,
        settings=settings,
        trace_id=trace_id,
        trace=records,
        clock=clock,
        llm=llm.scoped(who="agent", purpose="partner_followup"),
        gave_up_text=fallback,
        timeout_s=timeout_s,
        carried=carried,
    ):
        if isinstance(event, ErrorEvent):
            records.append({"type": "followup_error"})
            if not answered:
                yield TextEvent(delta=fallback)
        elif isinstance(event, StateEvent):
            if event.record is not None and record_out is not None:
                record_out.append(event.record)
        elif not isinstance(event, DoneEvent):
            answered = answered or isinstance(event, TextEvent)
            yield event


def _tool_step(
    message: ChatCompletionMessage,
    calls: list[ToolCall],
    ctx: TurnContext,
    evidence: TurnEvidence,
    step: int,
    convo: list[dict],
    records: list[dict],
    unsearched: set[str],
    photos: TurnPhotos,
    recorder: TurnRecorder,
) -> Iterator[Event]:
    """One tool step's events. Runs the calls, then adds each result, in call order, to the
    evidence and the conversation; an `ask_partners` report goes into `ctx.state` unless it would
    push the signed state past `max_state_bytes`, and so does a changed cart (the runtime checked
    its size). Then the photos of the store products the results showed go to the model in one
    message after the tool messages (`_attach_photos`). `recorder` notes the step for the turn's
    record, as the model saw it."""
    services, settings = ctx.services, ctx.settings
    if message.content and message.content.strip():
        records.append({"type": "narration", "step": step, "text": message.content})
    convo.append(_assistant_with_calls(message, calls))
    recorder.start_step(convo[-1])
    for call in calls:
        yield StepEvent(label=step_label(call))
        yield ToolCallEvent(call_id=call.id, name=call.name, arguments=_arguments(call))
    outcomes = run_tool_calls(calls, ctx, evidence, step)
    shown: list[tuple[str, ToolOutcome]] = []
    for call, outcome in zip(calls, outcomes, strict=True):
        signed = outcome.partner_report
        if signed is not None:
            size = services.signer.token_bytes(ctx.state.with_report(signed))
            if size > settings.max_state_bytes:
                outcome, signed = error_outcome(PARTNER_LIMIT_TEXT), None
                records.append(
                    {
                        "type": "state_full",
                        "step": step,
                        "call_id": call.id,
                        "bytes": size,
                    }
                )
        evidence.add(outcome, step)
        if call.name in _STORE_SEARCHES:
            if outcome.is_error:
                unsearched.update(_failed_catalogs(call, outcome, ctx))
            else:
                unsearched.difference_update(outcome.searched)  # a later success clears it
        yield ToolResultEvent(
            call_id=call.id,
            name=call.name,
            summary=outcome.summary,
            product_ids=outcome.product_ids,
            cards=result_cards(call.name, outcome),
        )
        convo.append({"role": "tool", "tool_call_id": call.id, "content": outcome.content})
        recorder.add_result(call, outcome)
        shown.append((call.name, outcome))
        if signed is not None:
            # The partner cap and the size check of later calls count this report.
            ctx.state = ctx.state.with_report(signed)
            yield PartnerReportEvent(report=signed)
        if outcome.cart is not None:
            ctx.state = ctx.state.with_cart(outcome.cart)
            records.append(
                {
                    "type": "cart",
                    "step": step,
                    "call_id": call.id,
                    "product_ids": [line.card.product_id for line in outcome.cart.lines],
                    "subtotal": outcome.cart.subtotal,
                }
            )
            yield CartEvent(cart=outcome.cart)
        if outcome.refused:
            records.append(
                {
                    "type": "gate_refusal",
                    "call_id": call.id,
                    "name": call.name,
                    "reason": outcome.refused,
                }
            )
    _attach_photos(ctx, photos, shown, convo, records, step, recorder)


def _attach_photos(
    ctx: TurnContext,
    photos: TurnPhotos,
    shown: list[tuple[str, ToolOutcome]],
    convo: list[dict],
    records: list[dict],
    step: int,
    recorder: TurnRecorder | None = None,
) -> None:
    """The photos of the store products one step's results showed, as one `user` message after
    its tool messages (`nackshop.agent.photos`), naming any shown product that gets none and had
    none this turn (past a cap, or once the route refused photos: then the note alone). Nothing
    when the service is off or the step showed no store product. Never raises: a photo problem
    never fails the turn."""
    product_photos = ctx.services.product_photos
    if product_photos is None:
        return
    try:
        plan, unsent = photos.plan(shown)
        started = time.monotonic()
        loaded = (
            product_photos.load(plan, timeout_s=ctx.settings.photo_fetch_timeout_s) if plan else []
        )
        message = photo_message(plan, loaded, unsent, refused=not photos.enabled)
    except Exception:
        log.exception("step %s: product photos could not be attached", step)
        return
    photos.record(plan, loaded, unsent)
    if message is None:
        return
    if plan:  # a message with photos, which a refusal replaces with a note naming them all
        photos.messages.append((message, [*(r.product_id for r in plan), *unsent]))
    convo.append(message)
    if recorder is not None:
        recorder.add_photos(message, plan, loaded, unsent, refused=not photos.enabled)
    pairs = list(zip(plan, loaded, strict=True))
    records.append(
        {
            "type": "product_photos",
            "step": step,
            "product_ids": [r.product_id for r, p in pairs if isinstance(p, bytes)],
            "missing": {"product_ids": [r.product_id for r, p in pairs if isinstance(p, NoPhoto)]},
            "unsent": {"product_ids": list(unsent)},
            "sizes": dict(Counter(r.size for r, p in pairs if isinstance(p, bytes))),
            "bytes": sum(len(p) for p in loaded if isinstance(p, bytes)),
            "fetch_ms": round((time.monotonic() - started) * 1000),
        }
    )


def _left(
    settings: Settings, clock: Callable[[], float], started: float, deadline_s: float
) -> float:
    """How long the next model call may wait, from what is left of the turn now."""
    return _call_timeout(settings, deadline_s - (clock() - started))


# A request carrying product photos that the route refuses with one of these is asked again
# without them. The provider list keeps only endpoints that took a full photo turn (31 images,
# December 9), so this is a safety net, kept on purpose: a provider's image limits can change
# without notice (Venice took at most 3 per prompt and Io Net 8 when measured), one photo or a
# request's size can still be refused (413, 415, 422), and an unused net costs nothing. The turn
# never fails over a product photo.
_PHOTO_REFUSALS = frozenset({400, 404, 413, 415, 422})


def _complete(
    llm: MeteredChatClient,
    settings: Settings,
    convo: list[dict],
    tools: list[dict],
    photos: TurnPhotos,
    records: list[dict],
    step: int,
    left: Callable[[], float],
    images: RequestImages | None,
    last: bool,
    timeout_s: float,
) -> ChatCompletion:
    """One step's model call, waiting `timeout_s`. When a request carrying this turn's product
    photos, or earlier turns' images, is refused (`_PHOTO_REFUSALS`), each photo message is
    replaced by a note naming its products as having no photo the model can see
    (`refused_message`), every earlier image reads as no longer attached (`images`), photos stay
    off for the rest of the turn (later steps name their products in a note instead), and the
    step is asked once more, waiting `left()`: what is left of the turn by then."""
    try:
        return llm.chat.completions.create(
            **_request(settings, convo, tools, last, timeout_s=timeout_s)
        )
    except openai.APIStatusError as error:
        carried = images.carried if images is not None else 0
        if (
            not (photos.messages or carried)
            or error.status_code not in _PHOTO_REFUSALS
            or _context_overflow(error)
        ):
            raise
        log.warning(
            "step %s: a request with product photos was refused (%s %s); asking without them",
            step,
            type(error).__name__,
            error.status_code,
        )
        records.append(
            {
                "type": "photos_dropped",
                "step": step,
                "error": f"{type(error).__name__} {error.status_code}",
                "provider": _refusing_provider(error),
            }
        )
        replaced = {id(message): ids for message, ids in photos.messages}
        convo[:] = [
            refused_message(replaced[id(message)]) if id(message) in replaced else message
            for message in convo
        ]
        for ids in replaced.values():
            photos.noted.update(ids)
        photos.messages.clear()
        photos.enabled = False
        if images is not None:
            images.drop_carried()
    return llm.chat.completions.create(**_request(settings, convo, tools, last, timeout_s=left()))


# A provider's refusal of a request longer than its context window, as OpenRouter and the
# inference servers word it ("maximum context length is ... tokens", vLLM's "context_length_
# exceeded"): never a photo refusal, since asking again without photos can't fix it. Only phrases
# about context or tokens: an image limit ("exceeds the maximum of 3 images") stays a refusal.
_CONTEXT_OVERFLOW = re.compile(
    r"context[ _-]?(?:length|window)|maximum context|too many (?:input )?tokens|"
    r"prompt is too long",
    re.IGNORECASE,
)


def _context_overflow(error: openai.APIStatusError) -> bool:
    """Whether a refused request was refused for its length: the error's message or body (its
    `message`, `code`, `metadata.raw`) names the context length. Never logs the text."""
    texts = [str(getattr(error, "message", "") or "")]
    body = error.body if isinstance(error.body, dict) else {}
    texts += [str(body.get(key) or "") for key in ("message", "code", "type")]
    metadata = body.get("metadata") if isinstance(body.get("metadata"), dict) else {}
    texts.append(str(metadata.get("raw") or ""))
    return any(_CONTEXT_OVERFLOW.search(text) for text in texts)


def _refusing_provider(error: openai.APIStatusError) -> str | None:
    """The provider OpenRouter names in an error's body (`metadata.provider_name`), or None: no
    message text, which could quote the request."""
    body = error.body if isinstance(error.body, dict) else {}
    metadata = body.get("metadata") if isinstance(body.get("metadata"), dict) else {}
    name = metadata.get("provider_name")
    return name if isinstance(name, str) else None


def _failed_catalogs(call: ToolCall, outcome: ToolOutcome, ctx: TurnContext) -> list[str]:
    """The catalogs a store search that errored left unsearched: its `filters.catalogs`, when the
    call was valid and really reached the store (the catalog was unavailable, it timed out, or
    the service failed). None for a gate's refusal, or an error the model is told to fix (bad or
    missing arguments, a photo search with no photo): the store was never in doubt."""
    if outcome.refused:
        return []
    model = SearchToolInput if call.name == "search" else FacetsToolInput
    try:
        inp = model.model_validate(parse_arguments(call))
    except ValidationError:
        return []
    if isinstance(inp, SearchToolInput) and inp.use_shopper_photo and not ctx.photo:
        return []
    return list(inp.filters.catalogs)


def _call_timeout(settings: Settings, left_s: float) -> float:
    """How long one model call may wait: `left_s` (what is left of the turn), but never more
    than `model_timeout_s` and never less than `MIN_MODEL_CALL_TIMEOUT_S` (unless
    `model_timeout_s` itself is less)."""
    return min(settings.model_timeout_s, max(MIN_MODEL_CALL_TIMEOUT_S, left_s))


def _request(
    settings: Settings, convo: list[dict], tools: list[dict], last: bool, *, timeout_s: float
) -> dict:
    """One step's model request. `timeout` is the SDK's per-request option, never sent to the
    model."""
    request: dict[str, Any] = {
        "model": settings.agent_model,
        "messages": convo,
        "tools": tools,
        "tool_choice": "none" if last else "auto",
        "parallel_tool_calls": True,
        "max_tokens": settings.agent_max_tokens,
        "timeout": timeout_s,
    }
    if settings.agent_temperature is not None:
        request["temperature"] = settings.agent_temperature
    if settings.agent_reasoning_effort:
        request["extra_body"] = {"reasoning": {"effort": settings.agent_reasoning_effort}}
    return request


def _tool_calls(message: ChatCompletionMessage, step: int, seen: set[str]) -> list[ToolCall]:
    """The reply's tool calls. A blank ID, or one already used this turn, gets one of the loop's
    own, so each tool result answers exactly one call. Arguments that aren't text become JSON
    text."""
    calls = []
    for index, raw in enumerate(message.tool_calls or []):
        function = getattr(raw, "function", None)
        call_id = getattr(raw, "id", None)
        if not isinstance(call_id, str) or not call_id or call_id in seen:
            call_id = f"nack_{step}_{index}"
            while call_id in seen:  # a carried turn's call may hold it
                call_id += "_"
        seen.add(call_id)
        name = getattr(function, "name", None)
        arguments = getattr(function, "arguments", None)
        if arguments is not None and not isinstance(arguments, str):
            # The SDK keeps whatever the provider sent, such as an object instead of JSON text.
            arguments = json.dumps(arguments, ensure_ascii=False, default=str)
        calls.append(
            ToolCall(call_id, name if isinstance(name, str) else str(name or ""), arguments or "")
        )
    return calls


def _draft(content: str | None, *, suggestable: bool) -> DraftAnswer | None:
    """The reply as a draft answer, or None when it holds no text for the shopper. When the
    button can't be suggested (partners on, or partner search not wired up), a suggestion is
    discarded, so its reason is cleared before its figures are checked."""
    draft = parse_answer(content or "")
    if not draft.text:
        return None
    return draft if suggestable else replace(draft, suggest_reason=None)


def _arguments(call: ToolCall) -> dict[str, Any]:
    """The call's arguments as a dict for events and the trace: parsed, or the raw text cut."""
    args = parse_arguments(call)
    return args if args is not None else {"raw": call.arguments[:_RAW_ARGUMENTS_CHARS]}


def _assistant_with_calls(message: ChatCompletionMessage, calls: list[ToolCall]) -> dict:
    """The tool step's reply as the history repeats it. Arguments that aren't one JSON object go
    back as "{}", as current vLLM coerces them: inference servers parse earlier calls' arguments,
    and older releases refuse the whole request when they can't. The call's error result already
    tells the model what was wrong."""
    return {
        "role": "assistant",
        "content": message.content or None,
        "tool_calls": [
            {
                "id": call.id,
                "type": "function",
                "function": {
                    "name": call.name,
                    "arguments": call.arguments if _is_json_object(call.arguments) else "{}",
                },
            }
            for call in calls
        ],
    }


def _is_json_object(text: str) -> bool:
    try:
        return isinstance(json.loads(text), dict)
    except (ValueError, TypeError, RecursionError):
        return False


def _model_call_record(
    step: int, completion: ChatCompletion, calls: list[ToolCall], llm: MeteredChatClient
) -> dict:
    usage = completion.usage
    return {
        "type": "model_call",
        "step": step,
        "finish_reason": completion.choices[0].finish_reason,
        "tool_calls": [
            {"call_id": call.id, "name": call.name, "arguments": _arguments(call)} for call in calls
        ],
        "usage": usage.model_dump(mode="json", exclude_none=True) if usage else None,
        "cost_usd": _call_cost(llm, completion),
        "served_by": getattr(completion, "provider", None),
    }


def _call_cost(llm: MeteredChatClient, completion: ChatCompletion) -> float | None:
    """This call's cost from the meter. Matched by request ID, since a tool still running past its
    timeout may add its own entries at any moment."""
    for entry in reversed(llm.meter.entries):
        if entry.request_id == completion.id and entry.who == llm.who:
            return entry.cost_usd
    return None

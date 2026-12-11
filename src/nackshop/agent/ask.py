"""`make ask`: one question to NACK from the terminal, for smoke runs and tuning.

    uv run python -m nackshop.agent.ask "question" [--photo PATH] [--partners] [--no-llm]

It runs the same turn the API runs, on `build_services`, and prints what happened: the retriever
in use, a dim line per step and tool result, the answer, the products it cites with their titles,
any partner suggestion and `Cost $x | trace <id> | served by <providers>`. A turn the guard
stopped (F97) prints `Stopped: <the fixed notice>` in place of an answer. A figure the checks
could not verify (F51) is printed underlined in yellow, its tags dropped, and named again in a
note under the answer. `--no-llm` lists the top project-catalog hits through the tool runtime with
no model call (free). Everything the model, a record or the shopper wrote is printed with
`markup=False`: rich would read square brackets as markup tags and drop them.
"""

import json
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console
from rich.text import Text

from nackshop.agent.evidence import TurnEvidence
from nackshop.agent.loop import run_turn
from nackshop.agent.services import Services, build_services
from nackshop.agent.state import ConversationState
from nackshop.agent.tools import ToolCall, TurnContext, run_tool_calls
from nackshop.api.photo import PhotoError, load_photo_file
from nackshop.config import Settings, get_settings
from nackshop.contracts.chat import ChatMessage
from nackshop.contracts.events import (
    CitationEvent,
    DoneEvent,
    ErrorEvent,
    PartnerReportEvent,
    StepEvent,
    StoppedEvent,
    SuggestPartnersEvent,
    TextEvent,
    ToolCallEvent,
    ToolResultEvent,
    split_unverified,
)

NO_KEY_HELP = (
    "OPENROUTER_API_KEY is not set, so there is no model to ask. Put it in .env "
    "(OPENROUTER_API_KEY=...), or export it, and run this again. "
    "`--no-llm` lists catalog hits without a model."
)
NO_LLM_HITS = 8
UNVERIFIED_STYLE = "bold yellow underline"
UNVERIFIED_NOTE = "Not verified against this turn's evidence (the web flags it): "


def _say(console: Console, text: str, **style) -> None:
    """Print text as it is: never read as markup, never auto-highlighted."""
    console.print(text, markup=False, highlight=False, **style)


def _dim(console: Console, text: str) -> None:
    _say(console, text, style="dim")


def _answer(console: Console, text: str) -> None:
    """The answer as the shopper reads it: each flagged figure in `UNVERIFIED_STYLE`, without its
    tags, then a note naming the flagged figures (the style alone is lost in plain output)."""
    pieces = split_unverified(text)
    line = Text()
    for piece, flagged in pieces:
        line.append(piece, style=UNVERIFIED_STYLE if flagged else "")
    console.print(line, highlight=False)
    figures = [piece for piece, flagged in pieces if flagged]
    if figures:
        _say(console, UNVERIFIED_NOTE + ", ".join(figures), style="yellow")


def _search_arguments(question: str, *, photo: bool) -> str:
    arguments = {"filters": {}, "k": NO_LLM_HITS, "use_shopper_photo": photo}
    if question.strip():
        arguments["text"] = question
    return json.dumps(arguments)


def _no_llm(
    question: str,
    photo: bytes | None,
    *,
    services: Services,
    settings: Settings,
    console: Console,
) -> int:
    """The top project-catalog hits, through the tool runtime the agent uses."""
    state = ConversationState()
    ctx = TurnContext(
        services,
        settings,
        services.turn_client(settings, "no-llm"),
        photo,
        history=[],
        state=state,
    )
    evidence = TurnEvidence(shopper_texts=[question], partner_reports=[])
    call = ToolCall("ask-1", "search", _search_arguments(question, photo=photo is not None))
    (outcome,) = run_tool_calls([call], ctx, evidence, 0)
    if outcome.is_error:
        _say(console, f"Search failed: {outcome.summary}")
        return 1
    hits = json.loads(outcome.content)["hits"]
    _say(console, f"{outcome.summary} (no model call)")
    for hit in hits:
        price = hit["price"]
        # The model's hits carry no listing year; the developer's view takes it from the card.
        year = outcome.cards[hit["product_id"]].listed_year
        shown = "no price" if price is None else f"{price['raw']} ({year} listing)"
        _say(console, f"{hit['product_id']}  {shown}  {hit['title']}")
    return 0


def ask(
    question: str,
    *,
    photo_path: Path | None,
    partners: bool,
    no_llm: bool,
    services: Services,
    settings: Settings,
    console: Console,
) -> int:
    """Run one question; 0 on an answer or a stopped turn, 1 on a missing key, a bad photo or an
    error event."""
    catalogs = ", ".join(services.live_catalogs)
    _say(console, f"Retriever: {services.retriever_kind} ({catalogs})", style="bold")
    if not no_llm and settings.openrouter_api_key is None:
        _say(console, NO_KEY_HELP)
        return 1
    photo: bytes | None = None
    if photo_path is not None:
        try:
            photo = load_photo_file(photo_path, settings).data
        except (PhotoError, OSError) as error:
            _say(console, f"Cannot use the photo: {error}")
            return 1
    if no_llm:
        if partners:
            _say(console, "--partners is ignored with --no-llm (there is no model to offer it to).")
        return _no_llm(question, photo, services=services, settings=settings, console=console)

    state = ConversationState()
    if partners:  # dev only: the button's click, signed into this one run
        state = state.with_partners_on(1)
    trace: list[dict] = []
    citations: list[CitationEvent] = []
    partner_titles: dict[str, str] = {}
    suggestion: str | None = None
    done: DoneEvent | None = None
    events = run_turn(
        [ChatMessage(role="user", content=question)],
        state=state,
        photo=photo,
        services=services,
        settings=settings,
        trace=trace,
    )
    for event in events:
        if isinstance(event, StepEvent):
            _dim(console, f"- {event.label}")
        elif isinstance(event, ToolCallEvent):
            _dim(console, f"  {event.name} {json.dumps(event.arguments, ensure_ascii=False)}")
        elif isinstance(event, ToolResultEvent):
            _dim(console, f"  -> {event.summary}")
        elif isinstance(event, PartnerReportEvent):
            for record in event.report.report.records:
                partner_titles[record.partner_id] = record.title
        elif isinstance(event, TextEvent):
            _say(console, "")
            _answer(console, event.delta)
        elif isinstance(event, CitationEvent):
            citations.append(event)
        elif isinstance(event, SuggestPartnersEvent):
            suggestion = event.reason
        elif isinstance(event, StoppedEvent):
            _say(console, "")
            _say(console, f"Stopped: {event.message}", style="bold")
        elif isinstance(event, ErrorEvent):
            _say(console, f"Error ({event.code}): {event.message}")
            return 1
        elif isinstance(event, DoneEvent):
            done = event
    _print_citations(console, citations, partner_titles, services)
    if suggestion is not None:
        _say(console, f"Suggests partner search: {suggestion}")
    if done is not None:
        _say(console, "")
        _say(console, _cost_line(done, trace), style="bold")
    return 0


def _print_citations(
    console: Console,
    citations: list[CitationEvent],
    partner_titles: dict[str, str],
    services: Services,
) -> None:
    if not citations:
        return
    own = [c.product_id for c in citations if c.catalog != "partner"]
    titles = {record.id: record.title for record in services.retriever.get_products(own)}
    titles.update(partner_titles)
    _say(console, "")
    _say(console, "Cited:")
    for citation in citations:
        title = titles.get(citation.product_id, "(title unavailable)")
        _say(console, f"  {citation.product_id} [{citation.catalog}]  {title}")


def _cost_line(done: DoneEvent, trace: list[dict]) -> str:
    line = f"Cost ${done.cost_usd:.4f} | trace {done.trace_id}"
    served = sorted(
        {
            record["served_by"]
            for record in trace
            if record.get("type") == "model_call" and record.get("served_by")
        }
    )
    return f"{line} | served by {', '.join(served)}" if served else line


def main(
    question: Annotated[str, typer.Argument(help="What to ask NACK.")],
    photo: Annotated[Path | None, typer.Option(help="A photo to send with the question.")] = None,
    partners: Annotated[bool, typer.Option(help="Turn partner search on (dev only).")] = False,
    no_llm: Annotated[bool, typer.Option(help="List catalog hits, no model call.")] = False,
) -> None:
    settings = get_settings()
    code = ask(
        question,
        photo_path=photo,
        partners=partners,
        no_llm=no_llm,
        services=build_services(settings),
        settings=settings,
        console=Console(),
    )
    raise typer.Exit(code)


if __name__ == "__main__":
    typer.run(main)

"""Write a shopper-style text query for each held-out photo (the text half of the Recall@k study).

A vision model on OpenRouter (the agent's model, `AGENT_MODEL`, over the same zero-data-retention
routing as the agent) looks at each held-out photo and writes what a shopper might type. It never
sees the catalog text. Results append to data/heldout/text-queries-2020.jsonl, one line per photo.
Safe to stop and re-run: photos already in the file are skipped, so nothing is paid for twice.

Needs OPENROUTER_API_KEY in .env (never printed). Run from the repo root:

    uv run reports/retrieval/scripts/text_queries.py --limit 5        # a first look, a few cents
    # other photos: --photos data/images/extended --ids ids.txt --out queries.jsonl
    caffeinate -i uv run reports/retrieval/scripts/text_queries.py > data/text-queries.log 2>&1 &

`caffeinate -i` keeps a Mac awake while it runs. `--max-cost` (default $5) stops the run by itself.
"""

import argparse
import logging
from pathlib import Path

import openai

from nackshop.config import get_settings
from nackshop.ledger.metered import openrouter_routing
from nackshop.retrieval.textqueries import generate

HELDOUT = Path("data/heldout/project-2020")
OUT = Path("data/heldout/text-queries-2020.jsonl")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, help="only the first N photos (sorted by product ID)")
    ap.add_argument("--workers", type=int, default=4, help="calls at a time (default 4)")
    ap.add_argument("--max-cost", type=float, default=5.0, help="stop at this many dollars")
    ap.add_argument("--model", help="default: AGENT_MODEL from the settings")
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--photos", type=Path, default=HELDOUT, help="folder of <id>.jpg photos")
    ap.add_argument("--ids", type=Path, help="a file of product IDs, one per line: only those")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")

    settings = get_settings()
    key = settings.openrouter_api_key
    if key is None:
        raise SystemExit("OPENROUTER_API_KEY is not set in .env")
    client = openai.OpenAI(
        base_url=settings.openrouter_base_url,
        api_key=key.get_secret_value(),
        timeout=120,
        max_retries=0,  # retries are ours: bounded, with backoff, and counted
    )
    photos = {path.stem: path for path in sorted(args.photos.glob("*.jpg"))}
    if args.ids:
        wanted = set(args.ids.read_text().split())
        photos = {pid: path for pid, path in photos.items() if pid in wanted}
    if args.limit:
        photos = dict(list(photos.items())[: args.limit])
    model = args.model or settings.agent_model
    print(f"{len(photos):,} photos, model {model}, {args.workers} at a time", flush=True)

    summary = generate(
        photos,
        client,
        model=model,
        out=args.out,
        workers=args.workers,
        max_cost_usd=args.max_cost,
        routing=openrouter_routing(settings),
        prices=(settings.agent_price_in_per_mtok, settings.agent_price_out_per_mtok),
    )
    print(
        f"wrote {summary.written:,}, already done {summary.skipped:,}, failed {summary.failed:,}; "
        f"{summary.prompt_tokens:,} prompt + {summary.completion_tokens:,} completion tokens; "
        f"cost ${summary.cost_usd:.4f}"
        + (f"; STOPPED: {summary.stopped}" if summary.stopped else "")
    )
    if summary.failed or summary.stopped:
        print("re-run the same command to retry the photos that failed")


if __name__ == "__main__":
    main()

"""How close to the best match must a product be to appear in a price- or rating-sorted search?

A sorted search takes the products that are relevant enough, then orders them by price or rating,
so "cheapest bike helmet" can return the cheapest thing that merely scores above the floor (a
bicycle bell, a costume helmet). `Floors.sorted_within` keeps only products within some distance of
the best score. This script measures, for several distances, how many of the products a sorted
search returns are really the kind of thing asked for.

The queries are 300 of the shopper queries written from the held-out photos (the unique-photo
ones, seeded). Each runs on the real retriever over the 2020 catalog on local Atlas (Voyage 512,
cached vectors, floors 0.72), sorted by price (cheapest first) and by rating, `k` = 5. A model
judges every (query, product) pair it has not judged before from the title and category only,
what the agent would see: "is this the kind of product the shopper asked for?". Judgements are
cached in data/judge/sorted-floor.jsonl, so a rerun costs nothing.

Needs local Atlas (`make up`) and OPENROUTER_API_KEY. Run from the repo root:
    uv run reports/retrieval/scripts/sorted_floor_study.py
"""

import json
import random
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import atlas_check
import openai
import pandas as pd
import recall
from pymongo import MongoClient

from nackshop.catalogs.document import render_document
from nackshop.catalogs.project import build_project_records
from nackshop.config import Settings, get_settings
from nackshop.contracts.retrieval import Hit, SearchFilters, SearchRequest
from nackshop.ledger.metered import openrouter_routing
from nackshop.retrieval.index import build_index
from nackshop.retrieval.search import AtlasRetriever, Floors

CATALOG = "project-2020"
SAMPLE = 300
K = 5
SORTS = ("price_asc", "rating")
WITHIN = (None, 0.12, 0.10, 0.08, 0.06, 0.05, 0.04, 0.03, 0.02)
CACHE = Path("data/judge/sorted-floor.jsonl")
PROMPT = (
    'A shopper asked a store assistant: "{query}"\n'
    "The assistant is considering this product.\n"
    "Product: {title}\nCategory: {category}\n"
    "Is it the kind of product the shopper asked for? Answer relevant = true if it is (the color, "
    "size or brand may differ), false if it is a different kind of product: an accessory or part "
    "for it, a costume or toy version of something else, or an unrelated item."
)
SCHEMA = {
    "type": "object",
    "properties": {"relevant": {"type": "boolean"}},
    "required": ["relevant"],
    "additionalProperties": False,
}
RETRIES = 6


def judge(client, model: str, routing: dict, query: str, hit: Hit) -> tuple[bool, float]:
    """One judgement, retrying rate limits and dropped connections with backoff. Returns the answer
    and what the call cost."""
    request = {
        "model": model,
        "messages": [
            {
                "role": "user",
                "content": PROMPT.format(
                    query=query, title=hit.title, category=" > ".join(hit.category_path) or "none"
                ),
            }
        ],
        "response_format": {
            "type": "json_schema",
            "json_schema": {"name": "judgement", "strict": True, "schema": SCHEMA},
        },
        "temperature": 0,
        "reasoning_effort": "none",
        "max_tokens": 40,
        "extra_body": {"provider": routing},
    }
    for attempt in range(RETRIES + 1):
        try:
            response = client.chat.completions.create(**request)
            cost = getattr(response.usage, "cost", 0.0) or 0.0
            return bool(json.loads(response.choices[0].message.content)["relevant"]), float(cost)
        except (openai.RateLimitError, openai.APIConnectionError, openai.InternalServerError):
            if attempt == RETRIES:
                raise
            time.sleep(min(2.0 ** (attempt + 1), 60.0))
    raise AssertionError("unreachable")


def main() -> None:
    settings, key = get_settings(), get_settings().openrouter_api_key
    assert key is not None, "OPENROUTER_API_KEY is not set in .env"
    client = openai.OpenAI(
        base_url=settings.openrouter_base_url,
        api_key=key.get_secret_value(),
        timeout=60,
        max_retries=0,
    )
    routing = openrouter_routing(settings)

    records = build_project_records(pd.read_parquet("data/raw/2020/0000.parquet"))
    rows = [json.loads(x) for x in Path("data/heldout/text-queries-2020.jsonl").open() if x.strip()]
    texts = {r["id"]: r["query"] for r in rows if r["shows_product"] and r["query"]}
    shared = recall.shared_photo_queries()
    ids = sorted(q for q in texts if q not in shared)
    ids = random.Random(0).sample(ids, SAMPLE)
    embedder = atlas_check.CachedEmbedder("voyage-512", records, texts)

    mongo = MongoClient(Settings().local_mongo_uri, serverSelectionTimeoutMS=5000)
    db = mongo["nackshop_sorted_floor_study"]
    try:
        build_index(
            records,
            [],
            lambda pid: (
                Path(f"data/images/project/{pid}.jpg").read_bytes()
                if Path(f"data/images/project/{pid}.jpg").exists()
                else None
            ),
            embedder,
            db,
            catalog=CATALOG,
            render=render_document,
        )
        filters = SearchFilters(catalogs=[CATALOG])
        runs: dict[tuple[str, float | None, str], list[Hit]] = {}
        for within in WITHIN:
            retriever = AtlasRetriever(
                {CATALOG: db}, embedder, floors=Floors(text=0.72, photo=0.72, sorted_within=within)
            )
            for sort in ("relevance", *SORTS):
                if sort == "relevance" and within is not None:
                    continue
                for q in ids:
                    request = SearchRequest(text=texts[q], filters=filters, sort=sort, k=K)
                    runs[(sort, within, q)] = retriever.search(request)
    finally:
        mongo.drop_database(db.name)
        mongo.close()

    # judge every pair not judged before
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    judged: dict[tuple[str, str], bool] = {}
    if CACHE.exists():
        for line in CACHE.read_text().splitlines():
            row = json.loads(line)
            judged[(row["query"], row["product_id"])] = row["relevant"]
    todo: dict[tuple[str, str], Hit] = {}
    for (_, _, q), hits in runs.items():
        for hit in hits:
            if (texts[q], hit.product_id) not in judged:
                todo[(texts[q], hit.product_id)] = hit
    print(
        f"{len(runs)} searches; {len(todo):,} new pairs to judge ({len(judged):,} cached)",
        flush=True,
    )
    spent = 0.0
    with ThreadPoolExecutor(8) as pool, CACHE.open("a") as sink:
        futures = {
            pair: pool.submit(judge, client, settings.agent_model, routing, pair[0], hit)
            for pair, hit in todo.items()
        }
        for (query, pid), future in futures.items():
            relevant, cost = future.result()
            judged[(query, pid)] = relevant
            spent += cost
            sink.write(json.dumps({"query": query, "product_id": pid, "relevant": relevant}) + "\n")
    print(f"judging cost ${spent:.4f}\n")

    def line(sort: str, within: float | None) -> str:
        precision = []
        bad_queries = few = none = shown = 0
        for q in ids:
            hits = runs[(sort, within, q)]
            marks = [judged[(texts[q], h.product_id)] for h in hits]
            precision += marks
            bad_queries += not all(marks)
            few += len(hits) < K
            none += not hits
            shown += len(hits)
        label = "none" if within is None else f"{within:.2f}"
        share = sum(precision) / max(len(precision), 1)
        return (
            f"| {label:5} | {share:.3f} | {bad_queries / len(ids):.3f} | {shown / len(ids):.2f} | "
            f"{few / len(ids):.3f} | {none / len(ids):.3f} |"
        )

    header = (
        "| within | share of results that fit | queries with an off-topic result | "
        "results per query (of 5) | queries with fewer than 5 | queries with none |\n"
        "| --- | --- | --- | --- | --- | --- |"
    )
    print(f"relevance order (the reference, no sort): \n{header}\n{line('relevance', None)}\n")
    for sort in SORTS:
        print(f"sorted by {sort}\n{header}")
        for within in WITHIN:
            print(line(sort, within))
        print()


if __name__ == "__main__":
    main()

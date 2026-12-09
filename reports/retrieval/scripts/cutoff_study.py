"""Is there a relevance score below which `search` should return nothing?

`search` always returns its best guesses, even for a question the store cannot answer. A cutoff
would let the agent see "nothing in this catalog fits" and say so, or move on to the 2023 range or
a partner. This script measures whether the top score tells the two cases apart.

In-catalog queries: the held-out photos and the shopper queries written from them (recall.py). Out
of catalog: 200 products from 2023 departments a toy-centred 2020 store does not carry
(Electronics, Tools, Automotive, Grocery, Beauty, Health, Appliances, Musical Instruments; seeded),
as photos and as the queries a model wrote from them. Voyage 512, the `both` index.

Scores are on Atlas's scale, (1 + cosine) / 2. Run from the repo root:
    uv run reports/retrieval/scripts/cutoff_study.py          # embeds the 200 photos once
"""

import json
from pathlib import Path

import numpy as np
import pandas as pd
import recall

from nackshop.catalogs.project import build_project_records
from nackshop.config import get_settings
from nackshop.retrieval.embedder import VoyageEmbedder

SETUP = "voyage-512"
FOLDER = recall.EMBEDDINGS / SETUP
IDS = Path("data/heldout/outofcatalog-ids.txt")
QUERIES = Path("data/heldout/text-queries-outofcatalog.jsonl")
GRID = [round(0.70 + 0.02 * i, 2) for i in range(11)]  # 0.70 to 0.90


def out_of_catalog_vectors() -> dict[str, tuple[list[str], np.ndarray]]:
    """The out-of-catalog photos' and queries' vectors, embedded once and cached."""
    photo_cache, text_cache = FOLDER / "ooc-photos.npz", FOLDER / "ooc-textq.npz"
    if not (photo_cache.exists() and text_cache.exists()):
        key = get_settings().voyage_api_key
        assert key is not None, "VOYAGE_API_KEY is not set in .env"
        embedder = VoyageEmbedder(key.get_secret_value(), dim=512)
        ids = IDS.read_text().split()
        photos = [Path(f"data/images/extended/{i}.jpg").read_bytes() for i in ids]
        np.savez(photo_cache, ids=np.array(ids), vectors=np.array(embedder.embed_images(photos)))
        rows = [json.loads(line) for line in QUERIES.read_text().splitlines()]
        rows = sorted((r["id"], r["query"]) for r in rows if r["shows_product"] and r["query"])
        vectors = embedder.embed_queries([q for _, q in rows])
        np.savez(text_cache, ids=np.array([i for i, _ in rows]), vectors=np.array(vectors))
        print("embedded the out-of-catalog set:", embedder.usage())
    result = {}
    for name, path in (("photo", photo_cache), ("text", text_cache)):
        data = np.load(path)
        vectors = data["vectors"].astype(np.float32)
        vectors /= np.linalg.norm(vectors, axis=1, keepdims=True)
        result[name] = ([str(i) for i in data["ids"]], vectors)
    return result


def scores_of(
    queries: np.ndarray, doc_ids, doc_vectors, photo_ids, photo_vectors, product_ids
) -> np.ndarray:
    """Every product's `both` score for every query, on Atlas's scale."""
    slot = {p: i for i, p in enumerate(product_ids)}
    both = np.maximum(
        recall.per_product(slot, photo_ids, photo_vectors, queries),
        recall.per_product(slot, doc_ids, doc_vectors, queries),
    )
    return (1 + both) / 2


def auc(positive: np.ndarray, negative: np.ndarray) -> float:
    """The chance a random in-catalog top score beats a random out-of-catalog one."""
    wins = (positive[:, None] > negative[None, :]).sum() + 0.5 * (
        positive[:, None] == negative[None, :]
    ).sum()
    return float(wins / (len(positive) * len(negative)))


def main() -> None:
    records = build_project_records(pd.read_parquet("data/raw/2020/0000.parquet"))
    title = {r.id: r.title for r in records}
    doc_ids, doc_vectors = recall.load(FOLDER, "docs")
    photo_ids, photo_vectors = recall.load(FOLDER, "photos")
    product_ids = sorted(set(doc_ids))
    shared = recall.shared_photo_queries()
    ooc = out_of_catalog_vectors()

    for kind, file in (("photo", "heldout"), ("text", "textq")):
        in_ids, in_vectors = recall.load(FOLDER, file)
        keep = [i for i, q in enumerate(in_ids) if q not in shared]
        in_ids, in_vectors = [in_ids[i] for i in keep], in_vectors[keep]
        scores = scores_of(in_vectors, doc_ids, doc_vectors, photo_ids, photo_vectors, product_ids)
        neg_ids, neg_vectors = ooc[kind]
        neg = scores_of(neg_vectors, doc_ids, doc_vectors, photo_ids, photo_vectors, product_ids)

        top_in, top_out = scores.max(axis=1), neg.max(axis=1)
        slot = {p: i for i, p in enumerate(product_ids)}
        target = np.array([scores[r, slot[q]] for r, q in enumerate(in_ids)])
        rank = (scores > target[:, None]).sum(axis=1) + 1  # strict rank of the target
        print(f"\n=== {kind} queries: {len(in_ids)} in catalog, {len(neg_ids)} out of catalog")
        for name, values in (
            ("in catalog, top score", top_in),
            ("in catalog, target's score", target),
            ("out of catalog, top score", top_out),
        ):
            q = np.percentile(values, [1, 5, 25, 50, 75, 95])
            print(f"  {name:28} p1 {q[0]:.3f}  p5 {q[1]:.3f}  p25 {q[2]:.3f}  median {q[3]:.3f}  "
                  f"p75 {q[4]:.3f}  p95 {q[5]:.3f}")  # fmt: skip
        print(f"  AUC of the top score, in against out of catalog: {auc(top_in, top_out):.3f}")
        print(
            "  threshold | in-catalog queries with a hit | Recall@10 kept | out-of-catalog "
            "queries still shown results"
        )
        base10 = (rank <= 10).mean()
        for t in GRID:
            kept_hit = (top_in >= t).mean()
            rec10 = ((rank <= 10) & (target >= t)).mean()
            print(f"  {t:9.2f} | {kept_hit:29.3f} | {rec10:6.3f} (of {base10:.3f}) | "
                  f"{(top_out >= t).mean():.3f}")  # fmt: skip
        worst = np.argsort(-top_out)[:5]
        print("  out-of-catalog queries with the highest top score, and what they matched:")
        for r in worst:
            best = product_ids[int(neg[r].argmax())]
            print(f"    {top_out[r]:.3f}  {neg_ids[r]}  ->  {title[best][:70]}")


if __name__ == "__main__":
    main()

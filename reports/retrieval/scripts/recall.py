"""Recall@k of photo queries and of text queries on the 2020 catalog, per cached embedding setup.

Photo queries are the held-out photos (a different photo of the same product, never one of the
catalog's main photos). Text queries are the shopper-style queries a vision model wrote from those
same photos (text_queries.py), for the photos that show the product. Each query is embedded by the
setup's own model and compared, by cosine, with:
  photos   the main photo of every product
  docs     the document text of every product
  both     a product keeps the better of its two scores (what `AtlasRetriever` does)
Ranks are over the whole catalog. Ties (`nackshop.retrieval.evaluation`): products with identical
main-photo bytes for `photos`; identical document text for `docs`; for `both`, identical main-photo
bytes with a photo query and identical document text with a text query. Lenient (the headline) and
strict are printed side by side.

Some held-out photos are byte-identical across several products (a brand's product-detail image,
a size chart): no search can tell which product was meant, and the text query written from such a
photo is the same for all of them. The headline leaves those queries out ("unique photos"); the
tables for all queries come beside it.

Run from the repo root, after embed_catalog.py, embed_clip.py and embed_text_queries.py have
filled data/embeddings/:
    uv run reports/retrieval/scripts/recall.py
    uv run reports/retrieval/scripts/recall.py --queries text --setups voyage-1024 --out t.md
No network, no key, no cost.
"""

import argparse
import collections
import csv
import glob
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd

from nackshop.catalogs.document import render_document
from nackshop.catalogs.project import build_project_records
from nackshop.retrieval.evaluation import EvalQuery, Result, evaluate, table, tie_groups

EMBEDDINGS = Path("data/embeddings")
DEFAULT_SETUPS = ("clip-vit-b32", "voyage-512", "voyage-1024")


def load(folder: Path, kind: str) -> tuple[list[str], np.ndarray]:
    """The cached vectors of one kind (docs, photos, heldout, textq), unit length, with IDs."""
    ids: list[str] = []
    chunks: list[np.ndarray] = []
    for path in sorted(glob.glob(str(folder / f"{kind}*.npz"))):
        data = np.load(path, allow_pickle=False)
        ids += [str(i) for i in data["ids"]]
        chunks.append(data["vectors"].astype(np.float32))
    if not chunks:
        raise SystemExit(f"no {kind} vectors in {folder}")
    vectors = np.vstack(chunks)
    vectors /= np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)
    return ids, vectors


def per_product(
    slot: dict[str, int], ids: list[str], vectors: np.ndarray, queries: np.ndarray
) -> np.ndarray:
    """Each product's score for each query (-inf for a product with no such vector)."""
    scores = np.full((len(queries), len(slot)), -np.inf, dtype=np.float32)
    scores[:, [slot[i] for i in ids]] = queries @ vectors.T
    return scores


def shared_photo_queries() -> set[str]:
    """Held-out queries whose photo bytes are identical to another query's photo."""
    digest = {
        path.stem: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in Path("data/heldout/project-2020").glob("*.jpg")
    }
    count = collections.Counter(digest.values())
    return {query for query, sha in digest.items() if count[sha] > 1}


QUERY_FILES = {"photo": "heldout", "text": "textq"}


def run_setup(
    folder: Path,
    queries_kind: str,
    text_ties: dict[str, frozenset[str]],
    photo_ties: dict[str, frozenset[str]],
    shared: set[str],
) -> dict[str, Result]:
    """Score the three variants (photos, docs, both) of one embedding setup for the `photo` or
    `text` queries, on all queries and on the queries with a unique photo."""
    doc_ids, doc_vectors = load(folder, "docs")
    photo_ids, photo_vectors = load(folder, "photos")
    query_ids, query_vectors = load(folder, QUERY_FILES[queries_kind])
    product_ids = sorted(set(doc_ids))  # a fixed order, so equal scores break by product ID
    slot = {pid: i for i, pid in enumerate(product_ids)}
    from_photos = per_product(slot, photo_ids, photo_vectors, query_vectors)
    from_docs = per_product(slot, doc_ids, doc_vectors, query_vectors)
    variants = {
        "photos": (from_photos, photo_ties),
        "docs": (from_docs, text_ties),
        "both": (
            np.maximum(from_photos, from_docs),
            photo_ties if queries_kind == "photo" else text_ties,
        ),
    }
    queries = [EvalQuery(id=q, target=q) for q in query_ids]
    unique = [query for query in queries if query.id not in shared]
    row_of = {q: i for i, q in enumerate(query_ids)}
    results: dict[str, Result] = {}
    for name, (scores, ties) in variants.items():
        orders = np.argsort(-scores, axis=1, kind="stable")  # best first, whole catalog
        ranked = {q: [product_ids[i] for i in orders[row_of[q]]] for q in query_ids}
        search = lambda query, ranked=ranked: ranked[query.id]  # noqa: E731
        results[f"{name}, unique photos"] = evaluate(unique, search, ties)
        results[f"{name}, all queries"] = evaluate(queries, search, ties)
    print(
        f"{folder.name}: {len(query_ids)} {queries_kind} queries, {len(product_ids):,} products",
        flush=True,
    )
    return results


def report(kind: str, setups: list[str], ties: tuple, shared: set[str]) -> str:
    """The Markdown tables of one kind of query over `setups`."""
    results: dict[str, Result] = {}
    for setup in setups:
        for name, result in run_setup(EMBEDDINGS / setup, kind, *ties, shared).items():
            results[f"{setup} / {name}"] = result

    def only(suffix: str) -> dict[str, Result]:
        return {k.removesuffix(f", {suffix}"): v for k, v in results.items() if k.endswith(suffix)}

    what = (
        "Photo queries (held-out photos)" if kind == "photo" else "Text queries (from the photos)"
    )
    return "\n\n".join(
        [
            f"## {what} on the 2020 catalog\n\n{len(shared)} held-out photos are identical to "
            "another query's photo; the headline leaves their queries out.",
            "### Lenient, unique photos (headline)\n\n"
            + table(only("unique photos"), which="lenient"),
            "### Strict, unique photos\n\n" + table(only("unique photos"), which="strict"),
            "### Lenient, all queries\n\n" + table(only("all queries"), which="lenient"),
            "### Strict, all queries\n\n" + table(only("all queries"), which="strict"),
        ]
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--setups", nargs="+", default=list(DEFAULT_SETUPS))
    ap.add_argument("--queries", nargs="+", choices=list(QUERY_FILES), default=list(QUERY_FILES))
    ap.add_argument("--out", type=Path, help="also write the tables to this Markdown file")
    args = ap.parse_args()

    records = build_project_records(pd.read_parquet("data/raw/2020/0000.parquet"))
    text_ties = tie_groups({r.id: render_document(r) for r in records})
    with open("data/images/project/checksums.tsv", newline="") as f:
        photo_ties = tie_groups(
            {r["product_id"]: r["sha256"] for r in csv.DictReader(f, delimiter="\t")}
        )
    shared = shared_photo_queries()

    text = "\n\n".join(
        report(kind, args.setups, (text_ties, photo_ties), shared) for kind in args.queries
    )
    print("\n" + text)
    if args.out:
        args.out.write_text(text + "\n")


if __name__ == "__main__":
    main()

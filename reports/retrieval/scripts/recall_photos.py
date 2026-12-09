"""Recall@k of photo queries on the 2020 catalog, for each cached embedding setup.

Queries are the held-out photos (a different photo of the same product, never one of the
catalog's main photos). Each is embedded by the setup's own model and compared, by cosine, with:
  photos   the main photo of every product
  docs     the document text of every product
  both     a product keeps the better of its two scores (what `AtlasRetriever` does)
Ranks are over the whole catalog. Ties (`nackshop.retrieval.evaluation`): for `photos` and `both`,
products with identical main-photo bytes; for `docs`, products with identical document text.
Lenient (the headline) and strict are printed side by side.

Run from the repo root, after embed_catalog.py / embed_clip.py have filled data/embeddings/:
    uv run reports/retrieval/scripts/recall_photos.py
    uv run reports/retrieval/scripts/recall_photos.py --setups voyage-1024 --out report.md
No network, no key, no cost.
"""

import argparse
import csv
import glob
from pathlib import Path

import numpy as np
import pandas as pd

from nackshop.catalogs.document import render_document
from nackshop.catalogs.project import build_project_records
from nackshop.retrieval.evaluation import EvalQuery, Result, evaluate, table, tie_groups

EMBEDDINGS = Path("data/embeddings")
DEFAULT_SETUPS = ("clip-vit-b32", "voyage-512", "voyage-1024")


def load(folder: Path, kind: str) -> tuple[list[str], np.ndarray]:
    """The cached vectors of one kind (docs, photos, heldout), unit length, with their IDs."""
    ids: list[str] = []
    chunks: list[np.ndarray] = []
    for path in sorted(glob.glob(str(folder / f"{kind}-*.npz"))):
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


def run_setup(
    folder: Path,
    text_ties: dict[str, frozenset[str]],
    photo_ties: dict[str, frozenset[str]],
) -> dict[str, Result]:
    """Score the three variants (photos, docs, both) of one embedding setup."""
    doc_ids, doc_vectors = load(folder, "docs")
    photo_ids, photo_vectors = load(folder, "photos")
    query_ids, query_vectors = load(folder, "heldout")
    product_ids = sorted(set(doc_ids))  # a fixed order, so equal scores break by product ID
    slot = {pid: i for i, pid in enumerate(product_ids)}
    from_photos = per_product(slot, photo_ids, photo_vectors, query_vectors)
    from_docs = per_product(slot, doc_ids, doc_vectors, query_vectors)
    variants = {
        "photos": (from_photos, photo_ties),
        "docs": (from_docs, text_ties),
        "both": (np.maximum(from_photos, from_docs), photo_ties),
    }
    queries = [EvalQuery(id=q, target=q) for q in query_ids]
    row_of = {q: i for i, q in enumerate(query_ids)}
    results: dict[str, Result] = {}
    for name, (scores, ties) in variants.items():
        orders = np.argsort(-scores, axis=1, kind="stable")  # best first, whole catalog
        ranked = {q: [product_ids[i] for i in orders[row_of[q]]] for q in query_ids}
        results[name] = evaluate(queries, lambda query, ranked=ranked: ranked[query.id], ties)
    print(f"{folder.name}: {len(query_ids)} queries over {len(product_ids):,} products", flush=True)
    return results


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--setups", nargs="+", default=list(DEFAULT_SETUPS))
    ap.add_argument("--out", type=Path, help="also write the tables to this Markdown file")
    args = ap.parse_args()

    records = build_project_records(pd.read_parquet("data/raw/2020/0000.parquet"))
    text_ties = tie_groups({r.id: render_document(r) for r in records})
    with open("data/images/project/checksums.tsv", newline="") as f:
        photo_ties = tie_groups(
            {r["product_id"]: r["sha256"] for r in csv.DictReader(f, delimiter="\t")}
        )

    results: dict[str, Result] = {}
    for setup in args.setups:
        for name, result in run_setup(EMBEDDINGS / setup, text_ties, photo_ties).items():
            results[f"{setup} / {name}"] = result

    text = "\n\n".join(
        [
            "Photo queries on the 2020 catalog (held-out photos).",
            "### Lenient (headline)\n\n" + table(results, which="lenient"),
            "### Strict\n\n" + table(results, which="strict"),
        ]
    )
    print("\n" + text)
    if args.out:
        args.out.write_text(text + "\n")


if __name__ == "__main__":
    main()

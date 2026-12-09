"""Does the real retriever on local Atlas agree with the in-memory Recall@k numbers?

Builds the 2020 catalog into a scratch database on local Atlas (`make up`) with `build_index`,
using the cached vectors of one setup (no model call, no cost), then runs the same photo and text
queries through `AtlasRetriever.search` and scores them beside the exact ranking (float cosine over
every product, `recall.py`). Atlas stores 8-bit vectors and searches approximately, so small
differences are expected; large ones would mean a bug in the index or the search.

`search` returns at most 50 products, so both sides are scored on their top 50 (a rank past 50 is a
miss), which is why the MRR here is slightly below `recall.md`'s.

Run from the repo root, after embed_catalog.py and embed_text_queries.py:
    make up
    uv run reports/retrieval/scripts/atlas_check.py                  # voyage-512
    uv run reports/retrieval/scripts/atlas_check.py --setup voyage-1024 --keep
"""

import argparse
import hashlib
import json
import statistics
import time
from pathlib import Path

import numpy as np
import pandas as pd
import recall  # the Recall@k runner next to this script
from pymongo import MongoClient

from nackshop.catalogs.document import render_document
from nackshop.catalogs.project import build_project_records
from nackshop.config import Settings
from nackshop.contracts.retrieval import SearchFilters, SearchRequest
from nackshop.retrieval.evaluation import EvalQuery, Result, evaluate, table, tie_groups
from nackshop.retrieval.index import build_index
from nackshop.retrieval.search import VOYAGE_512_FLOORS, AtlasRetriever

CATALOG = "project-2020"
TOP = 50  # the most `search` returns
OOC_QUERIES = Path("data/heldout/text-queries-outofcatalog.jsonl")


class CachedEmbedder:
    """Serves vectors from the cache by what was embedded: a document's text, a photo's bytes, a
    query's text. Satisfies the `Embedder` contract; never calls a model."""

    def __init__(self, setup: str, records, queries: dict[str, str]):
        folder = recall.EMBEDDINGS / setup
        self.model, self.dim = setup, int(recall.load(folder, "docs")[1].shape[1])
        doc_ids, doc_vectors = recall.load(folder, "docs")
        photo_ids, photo_vectors = recall.load(folder, "photos")
        held_ids, held_vectors = recall.load(folder, "heldout")
        text_ids, text_vectors = recall.load(folder, "textq")
        by_id = {r.id: render_document(r) for r in records}
        self._docs = {by_id[i]: v for i, v in zip(doc_ids, doc_vectors, strict=True)}
        self._photos = {}
        for ids, vectors, folder_of in (
            (photo_ids, photo_vectors, Path("data/images/project")),
            (held_ids, held_vectors, Path("data/heldout/project-2020")),
        ):
            for pid, vector in zip(ids, vectors, strict=True):
                digest = hashlib.sha256((folder_of / f"{pid}.jpg").read_bytes()).hexdigest()
                self._photos[digest] = vector
        self._queries = {queries[i]: v for i, v in zip(text_ids, text_vectors, strict=True)}
        self.ooc_photos: dict[str, bytes] = {}  # out-of-catalog photos and queries (cutoff study)
        self.ooc_texts: dict[str, str] = {}
        if (folder / "ooc-photos.npz").exists():
            ids, vectors = recall.load(folder, "ooc-photos")
            for pid, vector in zip(ids, vectors, strict=True):
                data = Path(f"data/images/extended/{pid}.jpg").read_bytes()
                self.ooc_photos[pid] = data
                self._photos[hashlib.sha256(data).hexdigest()] = vector
            ooc_rows = [json.loads(x) for x in OOC_QUERIES.read_text().splitlines()]
            ooc_text = {r["id"]: r["query"] for r in ooc_rows if r["shows_product"] and r["query"]}
            ids, vectors = recall.load(folder, "ooc-textq")
            for pid, vector in zip(ids, vectors, strict=True):
                self._queries[ooc_text[pid]] = vector
                self.ooc_texts[pid] = ooc_text[pid]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._docs[t].tolist() for t in texts]

    def embed_images(self, images: list[bytes]) -> list[list[float]]:
        return [self._photos[hashlib.sha256(b).hexdigest()].tolist() for b in images]

    def embed_query(self, text: str) -> list[float]:
        return self._queries[text].tolist()


def exact_rankings(setup: str, kind: str) -> dict[str, list[str]]:
    """The exact `both` ranking of every query, best first, cut to the top 50."""
    folder = recall.EMBEDDINGS / setup
    doc_ids, doc_vectors = recall.load(folder, "docs")
    photo_ids, photo_vectors = recall.load(folder, "photos")
    query_ids, query_vectors = recall.load(folder, recall.QUERY_FILES[kind])
    product_ids = sorted(set(doc_ids))
    slot = {pid: i for i, pid in enumerate(product_ids)}
    scores = np.maximum(
        recall.per_product(slot, photo_ids, photo_vectors, query_vectors),
        recall.per_product(slot, doc_ids, doc_vectors, query_vectors),
    )
    orders = np.argsort(-scores, axis=1, kind="stable")[:, :TOP]
    return {q: [product_ids[i] for i in orders[row]] for row, q in enumerate(query_ids)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--setup", default="voyage-512", choices=["voyage-512", "voyage-1024"])
    ap.add_argument("--keep", action="store_true", help="keep the scratch database afterwards")
    ap.add_argument("--floors", action="store_true", help="also check VOYAGE_512_FLOORS (512 only)")
    args = ap.parse_args()

    records = build_project_records(pd.read_parquet("data/raw/2020/0000.parquet"))
    rows = [json.loads(line) for line in Path("data/heldout/text-queries-2020.jsonl").open()]
    texts = {r["id"]: r["query"] for r in rows if r["shows_product"] and r["query"]}
    embedder = CachedEmbedder(args.setup, records, texts)

    client = MongoClient(Settings().local_mongo_uri, serverSelectionTimeoutMS=5000)
    db = client[f"nackshop_eval_2020_{args.setup.split('-')[1]}"]
    try:
        start = time.monotonic()
        stats = build_index(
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
        print(f"built {args.setup} index in {time.monotonic() - start:.0f} s: {stats}", flush=True)

        retriever = AtlasRetriever({CATALOG: db}, embedder)
        text_ties = tie_groups({r.id: render_document(r) for r in records})
        with open("data/images/project/checksums.tsv") as f:
            photo_ties = tie_groups(
                {line.split("\t")[0]: line.split("\t")[1] for line in f.read().splitlines()[1:]}
            )
        shared = recall.shared_photo_queries()
        filters = SearchFilters(catalogs=[CATALOG])

        results: dict[str, Result] = {}
        agree: dict[str, str] = {}
        for kind, ties in (("photo", photo_ties), ("text", text_ties)):
            exact = exact_rankings(args.setup, kind)
            ids = [q for q in exact if q not in shared]
            queries = [EvalQuery(id=q, target=q) for q in ids]
            held = Path("data/heldout/project-2020")
            atlas: dict[str, list[str]] = {}
            seconds: list[float] = []
            for q in ids:
                request = SearchRequest(
                    text=texts[q] if kind == "text" else None,
                    image=(held / f"{q}.jpg").read_bytes() if kind == "photo" else None,
                    filters=filters,
                    k=TOP,
                )
                begin = time.monotonic()
                atlas[q] = [hit.product_id for hit in retriever.search(request)]
                seconds.append(time.monotonic() - begin)
            results[f"{kind} / exact"] = evaluate(queries, lambda x, r=exact: r[x.id], ties)
            results[f"{kind} / Atlas"] = evaluate(queries, lambda x, r=atlas: r[x.id], ties)
            same_top = sum(
                atlas[q][0] == exact[q][0] or atlas[q][0] in ties[exact[q][0]] for q in ids
            )
            overlap = statistics.mean(
                len(set(atlas[q][:10]) & set(exact[q][:10])) / 10 for q in ids
            )
            agree[kind] = (
                f"top-1 the same (or tied) for {same_top}/{len(ids)} queries; mean top-10 overlap "
                f"{overlap:.3f}; median search {statistics.median(seconds) * 1000:.0f} ms"
            )
            print(f"{kind}: done", flush=True)

        if args.floors:
            floored = AtlasRetriever({CATALOG: db}, embedder, floors=VOYAGE_512_FLOORS)
            print(f"\nwith VOYAGE_512_FLOORS {VOYAGE_512_FLOORS}:")
            for kind, ties in (("photo", photo_ties), ("text", text_ties)):
                ids = [q for q in exact_rankings(args.setup, kind) if q not in shared]
                held = Path("data/heldout/project-2020")

                def ask_out(key, kind=kind) -> list[str]:
                    request = SearchRequest(
                        text=embedder.ooc_texts[key] if kind == "text" else None,
                        image=embedder.ooc_photos[key] if kind == "photo" else None,
                        filters=filters,
                        k=TOP,
                    )
                    return [hit.product_id for hit in floored.search(request)]

                def ask_in(q, kind=kind, held=held) -> list[str]:
                    request = SearchRequest(
                        text=texts[q] if kind == "text" else None,
                        image=(held / f"{q}.jpg").read_bytes() if kind == "photo" else None,
                        filters=filters,
                        k=TOP,
                    )
                    return [hit.product_id for hit in floored.search(request)]

                found = {q: ask_in(q) for q in ids}
                empty_in = sum(1 for q in ids if not found[q])
                queries = [EvalQuery(id=q, target=q) for q in ids]
                result = evaluate(queries, lambda x, r=found: r[x.id], ties)
                outside = embedder.ooc_texts if kind == "text" else embedder.ooc_photos
                shown = sum(1 for key in outside if ask_out(key))
                print(
                    f"{kind}: in catalog, {len(ids) - empty_in}/{len(ids)} queries still get "
                    f"results, Recall@1/5/10 "
                    f"{result.lenient.recall[1]:.3f}/{result.lenient.recall[5]:.3f}/"
                    f"{result.lenient.recall[10]:.3f}; out of catalog, {len(outside) - shown}/"
                    f"{len(outside)} queries get no results"
                )
    finally:
        if not args.keep:
            client.drop_database(db.name)
        client.close()

    print(f"\n{args.setup}, `both` index, lenient, queries with a unique photo, top {TOP}\n")
    print(table(results, which="lenient"))
    print()
    for kind, line in agree.items():
        print(f"{kind}: {line}")


if __name__ == "__main__":
    main()

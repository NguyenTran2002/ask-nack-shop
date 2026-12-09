"""Embed the 2020 catalog with Voyage and cache the vectors, for the Recall@k studies.

Three kinds of vectors per run, saved in chunks under data/embeddings/voyage-<dim>/ so an
interrupted run resumes and nothing is paid for twice:
  docs      each product's document (Cecilia's `render_document`, default fields), as a document
  photos    each product's main photo
  heldout   the held-out query photos (data/heldout/project-2020/)

Run from the repo root (reads VOYAGE_API_KEY from .env; never prints it):
    uv run reports/retrieval/scripts/embed_catalog.py --dim 1024
    uv run reports/retrieval/scripts/embed_catalog.py --dim 512
Prints what each run used against the free allowance (200M text tokens, 150B pixels).
"""

import argparse
import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from nackshop.catalogs.document import DEFAULT_FIELDS, render_document
from nackshop.catalogs.project import build_project_records
from nackshop.config import get_settings
from nackshop.retrieval.embedder import VoyageEmbedder

CHUNK = 256


def chunked(items: list, size: int):
    for start in range(0, len(items), size):
        yield start // size, items[start : start + size]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dim", type=int, required=True, choices=[512, 1024])
    ap.add_argument("--fields", default="", help="comma list of document fields (default: layout)")
    ap.add_argument("--tag", default="", help="folder suffix, e.g. a field variant's name")
    args = ap.parse_args()

    key = get_settings().voyage_api_key
    assert key is not None, "VOYAGE_API_KEY is not set in .env"
    embedder = VoyageEmbedder(key.get_secret_value(), dim=args.dim)
    out = Path(f"data/embeddings/voyage-{args.dim}{args.tag}")
    out.mkdir(parents=True, exist_ok=True)

    records = build_project_records(pd.read_parquet("data/raw/2020/0000.parquet"))
    fields = tuple(f for f in args.fields.split(",") if f) or None
    docs = [(r.id, render_document(r, None, fields or DEFAULT_FIELDS)) for r in records]
    photos = [
        (r.id, Path(f"data/images/project/{r.id}.jpg"))
        for r in records
        if Path(f"data/images/project/{r.id}.jpg").exists()
    ]
    heldout = sorted((p.stem, p) for p in Path("data/heldout/project-2020").glob("*.jpg"))
    print(f"{len(docs):,} documents, {len(photos):,} photos, {len(heldout):,} held-out photos")

    start = time.monotonic()
    jobs = (
        ("docs", docs, lambda batch: embedder.embed_documents([text for _, text in batch])),
        ("photos", photos, lambda batch: embedder.embed_images([p.read_bytes() for _, p in batch])),
        (
            "heldout",
            heldout,
            lambda batch: embedder.embed_images([p.read_bytes() for _, p in batch]),
        ),
    )
    for kind, items, embed in jobs:
        for index, batch in chunked(items, CHUNK):
            target = out / f"{kind}-{index:05d}.npz"
            if target.exists():
                continue
            vectors = np.array(embed(batch), dtype=np.float32)
            np.savez(target, ids=np.array([i for i, _ in batch]), vectors=vectors)
            done = min((index + 1) * CHUNK, len(items))
            print(
                f"[{time.monotonic() - start:6.0f} s] {kind}: {done:,}/{len(items):,}", flush=True
            )

    usage = embedder.usage()
    usage["seconds"] = round(time.monotonic() - start)
    print("this run used:", usage)
    total_file = out / "usage.json"  # adds up across resumed runs
    if total_file.exists():
        before = json.loads(total_file.read_text())
        usage = {name: value + before.get(name, 0) for name, value in usage.items()}
    total_file.write_text(json.dumps(usage, indent=2))
    print("total for this folder:", usage)


if __name__ == "__main__":
    main()

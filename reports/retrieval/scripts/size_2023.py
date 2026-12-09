"""How big is the 2023 index on Atlas, and where do the bytes go?

Builds the real 2023 records (`make raw-2023`), encodes every document `build_index` stores (BSON,
uncompressed; the layout is `schema.product_document` and `schema.vector_document`) and adds the
sizes up by field, at the given dimensions. Prints megabytes (1 MB = 1,000,000 bytes). Vectors are
random int8 of the right size (their content does not change their size), so nothing here calls
a model.

    uv run reports/retrieval/scripts/size_2023.py --dim 512
    make up && uv run reports/retrieval/scripts/size_2023.py --dim 512 --atlas 6000

`--atlas N` also builds a random sample of N products into a scratch database on local Atlas with
`build_index`, reads Atlas's own data size and how much the search indexes' folder in the
container grows, then scales both up to all products.
"""

import argparse
import gzip
import json
import random
import subprocess
from collections import Counter
from pathlib import Path

import bson
import numpy as np
import pandas as pd

from nackshop.catalogs.extended import build_extended_records
from nackshop.contracts.colors import ColorRecord
from nackshop.retrieval.schema import product_document, vector_document

MB = 1_000_000


def element_bytes(key: str, value) -> int:
    """The bytes one field takes inside a document (its name, type and value)."""
    return len(bson.encode({key: value})) - 5


class RandomEmbedder:
    """Random vectors of the right size: enough to measure storage."""

    model = "random"

    def __init__(self, dim: int):
        self.dim = dim
        self._rng = np.random.default_rng(1)

    def _vectors(self, n: int) -> list[list[float]]:
        return self._rng.standard_normal((n, self.dim)).tolist()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._vectors(len(texts))

    def embed_images(self, images: list[bytes]) -> list[list[float]]:
        return self._vectors(len(images))

    def embed_query(self, text: str) -> list[float]:
        return self._vectors(1)[0]


def container_megabytes(path: str) -> float:
    out = subprocess.run(
        ["docker", "exec", "ask-nack-shop-atlas-1", "du", "-sk", path],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return int(out.split()[0]) / 1000


def measure_on_atlas(records, colors, dim: int, n: int) -> None:
    from pymongo import MongoClient

    from nackshop.catalogs.document import render_document
    from nackshop.config import Settings
    from nackshop.retrieval.index import build_index

    sample = random.Random(0).sample(records, n)
    ids = {r.id for r in sample}
    client = MongoClient(Settings().local_mongo_uri, serverSelectionTimeoutMS=5000)
    db = client["nackshop_size_2023"]
    try:
        before = container_megabytes("/data/mongot")
        build_index(
            sample,
            [c for c in colors.values() if c.product_id in ids],
            lambda pid: b"photo",
            RandomEmbedder(dim),
            db,
            catalog="extended-2023",
            render=render_document,
        )
        search_mb = container_megabytes("/data/mongot") - before
        scale = len(records) / n
        print(f"\non local Atlas, {n:,} random products at {dim} dimensions, scaled x{scale:.1f}:")
        total = 0.0
        for name in ("products", "vectors"):
            data = db.command("collStats", name)["size"] / MB  # Atlas's own data size
            total += data
            print(f"  {name:9} data size {data * scale:7.1f} MB")
        print(f"  search indexes folder grew {search_mb:.1f} MB, scaled {search_mb * scale:.1f} MB")
        print(f"  data size in total: {total * scale:.1f} MB")
    finally:
        client.drop_database(db.name)
        client.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dim", type=int, default=512)
    ap.add_argument("--atlas", type=int, help="also measure a sample of N products on local Atlas")
    args = ap.parse_args()

    with gzip.open("data/raw/2023/extended-2023-raw.jsonl.gz", "rt") as handle:
        raw = (json.loads(line) for line in handle if line.strip())
        records = build_extended_records(raw, pd.read_csv("manifests/extended-2023.csv"))
    colors = {}
    for line in Path("manifests/colors-extended-2023.jsonl").read_text().splitlines():
        if line.strip():
            row = ColorRecord.model_validate_json(line)
            colors[row.product_id] = row
    print(f"{len(records):,} products, {len(colors):,} color rows, dimension {args.dim}")

    rng = np.random.default_rng(0)
    vector = [float(x) for x in rng.integers(-127, 128, args.dim)]
    product_bytes: Counter[str] = Counter()
    record_bytes: Counter[str] = Counter()
    vector_bytes: Counter[str] = Counter()
    n_vectors = 0
    for record in records:
        color = colors.get(record.id)
        doc = product_document(record, color)
        for key, value in doc.items():
            product_bytes[key] += element_bytes(key, value)
        for key, value in doc["record"].items():
            record_bytes[key] += element_bytes(key, value)
        for kind in ("text", "image"):
            if kind == "image" and not record.main_image_url:
                continue
            n_vectors += 1
            for key, value in vector_document(record, color, kind, vector).items():
                vector_bytes[key] += element_bytes(key, value)
    overhead_products = 5 * len(records)  # a document's own length and terminator
    overhead_vectors = 5 * n_vectors

    def show(title: str, counter: Counter[str], extra: int = 0) -> int:
        total = sum(counter.values()) + extra
        print(f"\n{title}: {total / MB:,.1f} MB")
        for key, size in counter.most_common():
            print(f"  {key:22} {size / MB:8.1f} MB  {size / total:6.1%}")
        return total

    products_total = show("products collection", product_bytes, overhead_products)
    show("  of which `record`, by field", record_bytes)
    vectors_total = show(
        f"vectors collection ({n_vectors:,} vectors)", vector_bytes, overhead_vectors
    )
    print(f"\ndocuments in total: {(products_total + vectors_total) / MB:,.1f} MB")
    if args.atlas:
        measure_on_atlas(records, colors, args.dim, args.atlas)


if __name__ == "__main__":
    main()

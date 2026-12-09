"""Embed the generated shopper queries (data/heldout/text-queries-2020.jsonl) for the text study.

One vector per query whose photo showed the product, saved as one file per setup:
data/embeddings/<setup>/textq.npz (`ids` are the target product IDs, `vectors`). Voyage embeds
them as queries (a few thousand tokens in all, inside the free allowance); CLIP runs locally.

Run from the repo root:
    uv run --group clip reports/retrieval/scripts/embed_text_queries.py            # all three
    uv run reports/retrieval/scripts/embed_text_queries.py --setups voyage-512     # one setup
"""

import argparse
import json
from pathlib import Path

import numpy as np

QUERIES = Path("data/heldout/text-queries-2020.jsonl")
EMBEDDINGS = Path("data/embeddings")
SETUPS = ("clip-vit-b32", "voyage-512", "voyage-1024")


def read_queries() -> tuple[list[str], list[str]]:
    """The target IDs and query texts of the queries worth embedding (the photo showed the
    product), in product-ID order."""
    rows = [json.loads(line) for line in QUERIES.read_text().splitlines() if line.strip()]
    usable = sorted((r["id"], r["query"]) for r in rows if r["shows_product"] and r["query"])
    return [i for i, _ in usable], [q for _, q in usable]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--setups", nargs="+", default=list(SETUPS), choices=SETUPS)
    args = ap.parse_args()
    ids, texts = read_queries()
    print(f"{len(texts):,} queries")

    for setup in args.setups:
        target = EMBEDDINGS / setup / "textq.npz"
        if target.exists():
            print(f"{setup}: already done")
            continue
        if setup == "clip-vit-b32":
            from embed_clip import ClipEmbedder  # the CLIP baseline's loader, next to this script

            vectors = ClipEmbedder().texts(texts)
        else:
            from nackshop.config import get_settings
            from nackshop.retrieval.embedder import VoyageEmbedder

            key = get_settings().voyage_api_key
            assert key is not None, "VOYAGE_API_KEY is not set in .env"
            embedder = VoyageEmbedder(key.get_secret_value(), dim=int(setup.split("-")[1]))
            vectors = np.array(embedder.embed_queries(texts), dtype=np.float32)
            print(f"{setup}: used {embedder.usage()}")
        target.parent.mkdir(parents=True, exist_ok=True)
        np.savez(target, ids=np.array(ids), vectors=vectors)
        print(f"{setup}: saved {vectors.shape}")


if __name__ == "__main__":
    main()

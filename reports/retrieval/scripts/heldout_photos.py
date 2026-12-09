"""Pick the held-out photo queries for the 2020 catalog: a different photo of the same product.

The index holds each product's main photo; a held-out query is its next product photo (not the
main one, not a placeholder), so a photo search is never handed the photo it is looking for.
Writes a manifest for `tools/fetch_images.py` (the alternate photo's URL goes in the
`main_image_url` column the tool reads), for a seeded sample of products whose main photo was
downloaded.

Run from the repo root (after `make raw-2020` and the 2020 photo download):
    uv run reports/retrieval/scripts/heldout_photos.py [--n 1000] [--seed 32027]
Then fetch:
    uv run tools/fetch_images.py --manifest data/heldout/project-2020.csv \
        --out data/heldout/project-2020 --concurrency 4
"""

import argparse
import csv
import importlib.util
import random
from pathlib import Path

import pandas as pd

BUILDER = Path("manifests/build_project_2020.py")  # the lead's rules for photo URLs
spec = importlib.util.spec_from_file_location("build_project_2020", BUILDER)
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)

ap = argparse.ArgumentParser()
ap.add_argument("--n", type=int, default=1000)
ap.add_argument("--seed", type=int, default=32027)
args = ap.parse_args()

raw = pd.read_parquet("data/raw/2020/0000.parquet")
with open("manifests/project-2020.csv", newline="") as f:
    manifest = list(csv.DictReader(f))
with open("data/images/project/checksums.tsv", newline="") as f:
    downloaded = {row["product_id"] for row in csv.DictReader(f, delimiter="\t")}

candidates = []
for row in manifest:
    if row["product_id"] not in downloaded:
        continue
    urls = builder.split_image_urls(raw.iloc[int(row["source_row"])]["Image"])
    others = [u for u in urls if builder.is_product_photo(u) and u != row["main_image_url"]]
    if others:
        candidates.append((row["product_id"], row["source_row"], others[0]))

random.Random(args.seed).shuffle(candidates)
chosen = sorted(candidates[: args.n])
out = Path("data/heldout/project-2020.csv")
out.parent.mkdir(parents=True, exist_ok=True)
with open(out, "w", newline="") as f:
    writer = csv.writer(f)
    writer.writerow(["product_id", "source_row", "main_image_url"])
    writer.writerows(chosen)
print(
    f"{len(downloaded):,} products with a downloaded main photo; {len(candidates):,} have another"
)
print(f"wrote {len(chosen):,} held-out photo URLs to {out}")

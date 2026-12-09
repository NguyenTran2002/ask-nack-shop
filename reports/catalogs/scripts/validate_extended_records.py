"""Build all 75,000 real 2023 records and check them; write reports/catalogs/2023-data-quality.md.

Run: uv run python reports/catalogs/scripts/validate_extended_records.py
"""

import gzip
import json
import re
import time
from collections import Counter
from pathlib import Path

import pandas as pd

from nackshop.catalogs.document import render_document
from nackshop.catalogs.extended import build_extended_records

manifest = pd.read_csv("manifests/extended-2023.csv")
with gzip.open("data/raw/2023/extended-2023-raw.jsonl.gz", "rt", encoding="utf-8") as f:
    raw = [json.loads(line) for line in f]
raw_before = json.dumps(raw[:2000], sort_keys=True)
start = time.time()
records = build_extended_records(raw, manifest)
seconds = time.time() - start
assert json.dumps(raw[:2000], sort_keys=True) == raw_before, "raw modified"
n = len(records)
by_id = {r.id: r for r in records}
src = {item["parent_asin"]: item for item in raw}
print(
    f"records {n} in {seconds:.1f}s | ids equal manifest: {set(by_id) == set(manifest.product_id)}"
)
print("order equals manifest:", [r.id for r in records] == list(manifest.product_id))
print(
    "rating_count == manifest rating_number:",
    all(
        by_id[p].rating_count == c
        for p, c in zip(manifest.product_id, manifest.rating_number, strict=True)
    ),
)
print(
    "main photo == manifest:",
    all(
        by_id[p].main_image_url == u
        for p, u in zip(manifest.product_id, manifest.main_image_url, strict=True)
    ),
)
print(
    "price == raw:",
    all(by_id[p].price is not None and by_id[p].price.low == src[p]["price"] for p in by_id),
)
print("all 2023 listings:", all(r.price is None or r.price.listed_year == 2023 for r in records))

fill = {
    "category": sum(bool(r.category_path) for r in records),
    "price": sum(r.price is not None for r in records),
    "age": sum(r.age is not None for r in records),
    "brand": sum(r.brand is not None for r in records),
    "rating": sum(r.rating is not None for r in records),
    "about": sum(r.about is not None for r in records),
    "specs": sum(r.specs is not None for r in records),
    "description": sum(r.description is not None for r in records),
    "main photo": sum(r.main_image_url is not None for r in records),
}
for k, v in fill.items():
    print(f"  {k}: {v:,} ({v / n:.1%})")
print("age_raw (contradictory):", sum("age_raw" in r.extras for r in records))
print(
    "categories from the department fallback:",
    sum(1 for r in records if not src[r.id]["categories"] and r.category_path),
)
print(
    "descriptions dropped as title repeats:",
    sum(
        1
        for r in records
        if r.description is None
        and src[r.id]["description"]
        and " ".join(src[r.id]["description"]).strip()
    ),
)

ODD = re.compile("[ ​]|  |</?[A-Za-z][^>]*>|\\bnan\\b")
for name in ("title", "about", "specs", "description", "brand"):
    values = [getattr(r, name) for r in records if getattr(r, name)]
    print(f"{name}: odd characters/tags left {sum(bool(ODD.search(v)) for v in values)}")
docs = {}
fields_all = ("title", "category", "about", "specs", "description", "price", "age", "brand")
for label, fields in {"default": ("title", "category", "about"), "all": fields_all}.items():
    docs[label] = [render_document(r, None, fields) for r in records]
    chars = sorted(len(d) for d in docs[label])
    print(
        f"documents {label}: mean {sum(chars) // n}, median {chars[n // 2]}, "
        f"p99 {chars[int(n * 0.99)]}, max {chars[-1]}, empty {sum(not d for d in docs[label])}"
    )
print(
    "render deterministic:",
    docs["all"][:500] == [render_document(r, None, fields_all) for r in records[:500]],
)
print(
    "ages, forms:", Counter("up" if r.age.max_months is None else "range" for r in records if r.age)
)
by_dept = Counter(manifest.department)
out = [
    "# 2023 extended records: data-quality counts",
    "",
    "Built from `data/raw/2023/extended-2023-raw.jsonl.gz` and `manifests/extended-2023.csv` by",
    f"`build_extended_records` ({n:,} records, {seconds:.1f} s). Reproduce:",
    "`uv run python reports/catalogs/scripts/validate_extended_records.py`.",
    "",
    "## Fields",
    "",
    "| Field | Records | Share |",
    "| --- | ---: | ---: |",
]
out += [f"| {k} | {v:,} | {v / n:.1%} |" for k, v in fill.items()]
out += ["", "## Departments (from the manifest)", "", "| Department | Records |", "| --- | ---: |"]
out += [f"| {k} | {v:,} |" for k, v in by_dept.most_common()]
Path("reports/catalogs/2023-data-quality.md").write_text("\n".join(out) + "\n")

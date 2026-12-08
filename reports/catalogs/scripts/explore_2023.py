"""Measure the real 2023 raw records (read-only).

Run: uv run python reports/catalogs/scripts/explore_2023.py
"""

import collections
import gzip
import json
import re

import pandas as pd

manifest = pd.read_csv("manifests/extended-2023.csv")
rows = []
with gzip.open("data/raw/2023/extended-2023-raw.jsonl.gz", "rt", encoding="utf-8") as f:
    for line in f:
        rows.append(json.loads(line))
print("records", len(rows), "| manifest", len(manifest))
print("keys", collections.Counter(k for r in rows for k in r).most_common())
ids = [r["parent_asin"] for r in rows]
print(
    "unique ids",
    len(set(ids)),
    "| in manifest",
    len(set(ids) & set(manifest.product_id)),
    "| order equals manifest",
    ids == list(manifest.product_id),
)
print("sample", json.dumps(rows[0])[:900])
for key in ["price", "average_rating", "rating_number", "store", "title", "main_category"]:
    vals = [r.get(key) for r in rows]
    print(key, "types", dict(collections.Counter(type(v).__name__ for v in vals)))
prices = [r["price"] for r in rows]
strs = [p for p in prices if isinstance(p, str)]
print("price str forms", collections.Counter(re.sub(r"\d", "9", p) for p in strs).most_common(8))
nums = [p for p in prices if isinstance(p, (int, float)) and not isinstance(p, bool)]
print(
    "price numeric",
    len(nums),
    "min",
    min(nums),
    "max",
    max(nums),
    "| bool",
    sum(isinstance(p, bool) for p in prices),
)
print("non-integer-cent numerics", sum(1 for p in nums if round(p, 2) != p))
print(
    "store blank/None",
    sum(not (isinstance(r.get("store"), str) and r["store"].strip()) for r in rows),
    "| store w/ outer space",
    sum(isinstance(r.get("store"), str) and r["store"] != r["store"].strip() for r in rows),
)
print(
    "title blank", sum(not (isinstance(r.get("title"), str) and r["title"].strip()) for r in rows)
)
for key in ["features", "description", "categories"]:
    vals = [r.get(key) for r in rows]
    print(
        key,
        "types",
        dict(collections.Counter(type(v).__name__ for v in vals)),
        "| empty list",
        sum(v == [] for v in vals),
    )
print("details types", collections.Counter(type(r.get("details")).__name__ for r in rows))
print(
    "categories depth",
    collections.Counter(
        len(r["categories"]) for r in rows if isinstance(r.get("categories"), list)
    ).most_common(8),
)
print("main_category top", collections.Counter(r.get("main_category") for r in rows).most_common(6))
print("features sample", rows[5].get("features"))
print("description sample", str(rows[5].get("description"))[:300])
print("categories sample", rows[5].get("categories"), rows[5].get("main_category"))
print("details sample", json.dumps(rows[5].get("details"))[:400])
det = collections.Counter(
    k for r in rows if isinstance(r.get("details"), dict) for k in r["details"]
)
print("details keys", det.most_common(12))
age_keys = [k for k in det if "age" in k.lower()]
print("age-like detail keys", [(k, det[k]) for k in age_keys])
print(
    "rating missing",
    sum(r.get("rating_number") is None for r in rows),
    "| avg rating missing",
    sum(r.get("average_rating") is None for r in rows),
    "| avg out of 0..5",
    sum(
        1 for r in rows if r.get("average_rating") is not None and not 0 <= r["average_rating"] <= 5
    ),
)
m = manifest.set_index("product_id")
print(
    "rating_number equals manifest",
    sum(r.get("rating_number") == m.loc[r["parent_asin"], "rating_number"] for r in rows),
)
print("manifest photo blank", manifest.main_image_url.isna().sum())
html_hits = sum(
    1 for r in rows for t in (r.get("features") or []) if re.search(r"<[a-z]+[^>]*>|&[a-z]+;", t)
)
print("features with html/entities", html_hits)
print("title nbsp/zero-width", sum(bool(re.search("[ ​]", r["title"])) for r in rows))
print("bad ids", sum(not re.fullmatch(r"[A-Z0-9]{10}", i) for i in ids))

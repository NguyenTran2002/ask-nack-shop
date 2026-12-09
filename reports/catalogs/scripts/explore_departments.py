"""Departments vs top-level category names in the 2023 records (for the fallback, F29).

Run: uv run python reports/catalogs/scripts/explore_departments.py
"""

import gzip
import json
from collections import Counter, defaultdict

import pandas as pd

manifest = pd.read_csv("manifests/extended-2023.csv")
dept = dict(zip(manifest["product_id"], manifest["department"], strict=True))
with gzip.open("data/raw/2023/extended-2023-raw.jsonl.gz", "rt", encoding="utf-8") as f:
    raw = [json.loads(line) for line in f]
top = defaultdict(Counter)
missing = Counter()
for item in raw:
    d = dept[item["parent_asin"]]
    cats = item.get("categories")
    if isinstance(cats, list) and cats:
        top[d][cats[0]] += 1
    else:
        missing[(d, item.get("main_category"))] += 1
print("departments:", sorted(set(dept.values())))
for d in sorted(set(dept.values())):
    print(
        d,
        "| categorized top-levels:",
        top[d].most_common(3),
        "| uncategorized:",
        sum(v for (dd, _), v in missing.items() if dd == d),
    )
print("uncategorized by (dept, main_category):", missing.most_common(12))
all_top = Counter(c for t in top.values() for c in t.elements())
print("top-level names with 'Amazon':", {k: v for k, v in all_top.items() if "amazon" in k.lower()})
print("distinct top-level names:", len(all_top), all_top.most_common(30))

"""Which 2020 products cannot be told apart: identical document text, or a shared main photo.

Run from the repo root (after `make raw-2020`): uv run reports/retrieval/scripts/ties.py
Uses Cecilia's real records and `render_document` with the default fields.
"""

import csv
from collections import defaultdict

import pandas as pd

from nackshop.catalogs.document import render_document
from nackshop.catalogs.project import build_project_records


def groups(keys: dict[str, str]) -> list[list[str]]:
    by_key: dict[str, list[str]] = defaultdict(list)
    for product_id, key in keys.items():
        by_key[key].append(product_id)
    return [ids for ids in by_key.values() if len(ids) > 1]


records = build_project_records(pd.read_parquet("data/raw/2020/0000.parquet"))
title = {r.id: r.title for r in records}
same_text = groups({r.id: render_document(r) for r in records})
with open("manifests/project-2020.csv", newline="") as f:
    photo_url = {r["product_id"]: r["main_image_url"] for r in csv.DictReader(f)}
same_photo = groups({pid: url for pid, url in photo_url.items() if url and pid in title})

for name, found in (("identical document text", same_text), ("shared main photo", same_photo)):
    members = sum(len(g) for g in found)
    print(f"\n{name}: {len(found)} groups, {members} products (of {len(records):,})")
    print("  group sizes:", sorted({len(g) for g in found}))
    for ids in found[:4]:
        print("  -", ", ".join(ids))
        for pid in ids[:3]:
            print("      ", pid, title[pid][:80])
both = {frozenset(g) for g in same_text} & {frozenset(g) for g in same_photo}
print(f"\ngroups that are both: {len(both)}")

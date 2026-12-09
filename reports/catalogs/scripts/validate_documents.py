"""Render every real 2020 document and check it; write the data-quality counts and samples.

Run: uv run python reports/catalogs/scripts/validate_documents.py
Writes reports/catalogs/project-2020-records.md
"""

import json
import re
import statistics
from collections import Counter
from pathlib import Path

import pandas as pd

from nackshop.catalogs.document import DEFAULT_FIELDS, render_document
from nackshop.catalogs.project import build_project_records
from nackshop.contracts.colors import ColorRecord

raw = pd.read_parquet("data/raw/2020/0000.parquet")
records = build_project_records(raw)
colors = {}
path = Path("manifests/colors-project-2020.jsonl")
if path.exists():
    for line in path.read_text().splitlines():
        if line.strip():
            c = ColorRecord.model_validate_json(line)
            colors[c.product_id] = c
n = len(records)
print(
    "records",
    n,
    "| color rows",
    len(colors),
    "| records with a primary color",
    sum(1 for r in records if r.id in colors and colors[r.id].color_primary),
)
print("color ids not in records:", len(set(colors) - {r.id for r in records}))

ALL = ("title", "category", "about", "specs", "description", "price", "age", "brand", "color")
variants = {
    f"default ({', '.join(DEFAULT_FIELDS)})": DEFAULT_FIELDS,
    "title only": ("title",),
    "+ color": ("title", "category", "about", "color"),
    "+ price, age, color": ("title", "category", "about", "price", "age", "color"),
    "all fields": ALL,
}
stats = []
for name, fields in variants.items():
    docs = [render_document(r, colors.get(r.id), fields) for r in records]
    again = [render_document(r, colors.get(r.id), fields) for r in records]
    assert docs == again, "not deterministic"
    bad = sum(bool(re.search(r"\bnan\b|\bNone\b", d)) for d in docs)
    empty = sum(not d.strip() for d in docs)
    chars = sorted(len(d) for d in docs)
    stats.append(
        (
            name,
            bad,
            empty,
            int(statistics.mean(chars)),
            chars[len(chars) // 2],
            chars[int(len(chars) * 0.99)],
            chars[-1],
            len(set(docs)),
        )
    )
    print(
        f"{name}: nan/None {bad}, empty {empty}, chars mean {stats[-1][3]} median {stats[-1][4]} "
        f"p99 {stats[-1][5]} max {chars[-1]}, distinct docs {len(set(docs))}"
    )

fill = {
    "category": sum(bool(r.category_path) for r in records),
    "price": sum(r.price is not None for r in records),
    "age": sum(r.age is not None for r in records),
    "about": sum(r.about is not None for r in records),
    "specs": sum(r.specs is not None for r in records),
    "description": sum(r.description is not None for r in records),
    "main photo": sum(r.main_image_url is not None for r in records),
    "color (primary)": sum(1 for r in records if r.id in colors and colors[r.id].color_primary),
}
by_top = Counter(r.category_path[0] if r.category_path else "(uncategorized)" for r in records)

samples = [
    next(r for r in records if r.id == pid)
    for pid in ("B0164GYRBG", "B07944PNH6", "B005M02UHY", "B000MREJQ2")
    if any(r.id == pid for r in records)
]
sparse = [r for r in records if not (r.about or r.specs or r.description or r.category_path)][:1]
out = [
    "# 2020 project records: data-quality counts and sample documents",
    "",
    f"Built from `data/raw/2020/0000.parquet` by `build_project_records` ({n:,} records, one per",
    "product). Reproduce: `uv run python reports/catalogs/scripts/validate_documents.py`.",
    "",
    "## How many records have each field",
    "",
    "| Field | Records | Share |",
    "| --- | ---: | ---: |",
]
for k, v in fill.items():
    out.append(f"| {k} | {v:,} | {v / n:.1%} |")
out += ["", "## Top-level categories", "", "| Category | Records |", "| --- | ---: |"]
out += [f"| {k} | {v:,} |" for k, v in by_top.most_common(8)]
out += [
    "",
    "## Document size by field choice",
    "",
    "| Fields | nan/None | Empty | Mean chars | Median | p99 | Max | Distinct docs |",
    "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
]
out += [
    f"| {s[0]} | {s[1]} | {s[2]} | {s[3]:,} | {s[4]:,} | {s[5]:,} | {s[6]:,} | {s[7]:,} |"
    for s in stats
]
out += ["", "## Sample documents (all fields)", ""]
for r in [*samples, *sparse]:
    out += [
        f"### {r.id}",
        "",
        "```text",
        render_document(r, colors.get(r.id), ALL)[:1500],
        "```",
        "",
    ]
Path("reports/catalogs/project-2020-records.md").write_text("\n".join(out))
print(json.dumps(fill))

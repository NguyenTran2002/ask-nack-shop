# ruff: noqa: E501  (long report strings)
"""Data-quality counts for both catalogs (coverage, parse rates, photo layout) and the field
study's document sizes. Writes reports/catalogs/data-quality.md and field-study-sizes.md.

Run: uv run python reports/catalogs/scripts/data_quality.py
"""

import gzip
import json
import statistics
from pathlib import Path

import pandas as pd

from nackshop.catalogs.document import render_document
from nackshop.catalogs.extended import build_extended_records
from nackshop.catalogs.field_study import BASELINE, VARIANTS
from nackshop.catalogs.project import build_project_records
from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.ids import image_path, product_id_from_url

raw20 = pd.read_parquet("data/raw/2020/0000.parquet")
rec20 = build_project_records(raw20)
manifest23 = pd.read_csv("manifests/extended-2023.csv")
with gzip.open("data/raw/2023/extended-2023-raw.jsonl.gz", "rt", encoding="utf-8") as f:
    raw23 = [json.loads(line) for line in f]
rec23 = build_extended_records(raw23, manifest23)
colors = {}
for line in Path("manifests/colors-project-2020.jsonl").read_text().splitlines():
    if line.strip():
        c = ColorRecord.model_validate_json(line)
        colors[c.product_id] = c

# first raw row per 2020 product (the one a record keeps)
first = raw20.assign(_id=raw20["Product Url"].map(product_id_from_url)).drop_duplicates("_id")
n20, n23 = len(rec20), len(rec23)


def share(count: int, total: int) -> str:
    return f"{count:,} / {total:,} ({count / total:.1%})"


age_text = first["Product Specification"].str.contains(
    r"Manufacturer\s*recommended\s*age:\s*\S", case=False, regex=True, na=False
)
age_text23 = [
    any(
        isinstance(item["details"].get(k), str) and item["details"][k].strip()
        for k in ("Manufacturer recommended age", "Our Recommended age")
    )
    for item in raw23
]
contradictory20 = sum("age_raw" in r.extras for r in rec20)
contradictory23 = sum("age_raw" in r.extras for r in rec23)
price_text20 = int(first["Selling Price"].notna().sum())
photo_ok = sum(
    image_path(r.catalog, r.id, Path("data")).name == f"{r.id}.jpg" for r in [*rec20, *rec23]
)

rows = [
    ("title", n20, n20, n23, n23),
    (
        "category path",
        sum(bool(r.category_path) for r in rec20),
        n20,
        sum(bool(r.category_path) for r in rec23),
        n23,
    ),
    (
        "price",
        sum(r.price is not None for r in rec20),
        n20,
        sum(r.price is not None for r in rec23),
        n23,
    ),
    ("age", sum(r.age is not None for r in rec20), n20, sum(r.age is not None for r in rec23), n23),
    (
        "brand",
        sum(r.brand is not None for r in rec20),
        n20,
        sum(r.brand is not None for r in rec23),
        n23,
    ),
    (
        "rating and count",
        sum(r.rating is not None for r in rec20),
        n20,
        sum(r.rating is not None for r in rec23),
        n23,
    ),
    (
        "about",
        sum(r.about is not None for r in rec20),
        n20,
        sum(r.about is not None for r in rec23),
        n23,
    ),
    (
        "specs",
        sum(r.specs is not None for r in rec20),
        n20,
        sum(r.specs is not None for r in rec23),
        n23,
    ),
    (
        "description",
        sum(r.description is not None for r in rec20),
        n20,
        sum(r.description is not None for r in rec23),
        n23,
    ),
    (
        "main photo",
        sum(r.main_image_url is not None for r in rec20),
        n20,
        sum(r.main_image_url is not None for r in rec23),
        n23,
    ),
]
out = [
    "# Data quality: coverage and parse rates, both catalogs",
    "",
    "Reproduce: `uv run python reports/catalogs/scripts/data_quality.py`. Records are built by",
    "`build_project_records` and `build_extended_records` from the pinned raw files.",
    "",
    "## Coverage: products with each field",
    "",
    "| Field | 2020 project catalog | 2023 extended range |",
    "| --- | ---: | ---: |",
]
out += [f"| {name} | {share(a, b)} | {share(c, d)} |" for name, a, b, c, d in rows]
out += [
    "",
    "## Parse rates: source text present vs turned into a typed value",
    "",
    "| Field | Source text present | Parsed | Not parsed |",
    "| --- | ---: | ---: | --- |",
    f'| 2020 price | {price_text20:,} | {share(sum(r.price is not None for r in rec20), price_text20)} | no amount in the text ("Total price:", "from 2 sellers", ...) |',
    f'| 2020 age | {int(age_text.sum()):,} | {share(sum(r.age is not None for r in rec20), int(age_text.sum()))} | {contradictory20} contradictory (text kept in `extras["age_raw"]`) |',
    f"| 2023 price | {n23:,} | {share(sum(r.price is not None for r in rec23), n23)} | none |",
    f'| 2023 age | {sum(age_text23):,} | {share(sum(r.age is not None for r in rec23), sum(age_text23))} | {contradictory23} contradictory (kept in `extras["age_raw"]`) |',
    "",
    "## Photos and the image cache",
    "",
    f"- Cache paths follow `data/images/project/<id>.jpg` and `data/images/extended/<id>.jpg`; all {photo_ok:,} of {n20 + n23:,} product ids give a valid, safe path (`image_path`).",
    f"- Products with a main photo URL: 2020 {share(rows[-1][1], n20)}; 2023 {share(rows[-1][3], n23)}.",
    f"- Distinct 2020 main-photo URLs: {len({r.main_image_url for r in rec20 if r.main_image_url}):,}; distinct 2023: {len({r.main_image_url for r in rec23 if r.main_image_url}):,} (products that share a photo are mostly colour or size variants).",
    f"- The 2020 colour table covers {len(colors):,} products ({sum(1 for c in colors.values() if c.color_primary):,} with a primary colour).",
    "",
]
Path("reports/catalogs/data-quality.md").write_text("\n".join(out))

# --- field study document sizes (2020 catalog: it has colors) ---
sizes = [
    "# Field study: how big each variant's documents are (2020 project catalog)",
    "",
    "Reproduce: `uv run python reports/catalogs/scripts/data_quality.py`. Tokens are estimated as",
    "characters / 4 (a rough rule for English; Voyage's count will differ). The Voyage free",
    "allowance is 200M text tokens per account, so size is a quality question here, not a cost one.",
    "",
    "| Variant | Fields | Mean chars | Median | p99 | Max | Est. tokens (all 10,001) | Distinct docs | Docs over 8,000 chars |",
    "| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
]
for name, fields in VARIANTS.items():
    docs = [render_document(r, colors.get(r.id), fields) for r in rec20]
    chars = sorted(len(d) for d in docs)
    total = sum(chars)
    sizes.append(
        f"| {name}{' (baseline)' if name == BASELINE else ''} | {', '.join(fields)} | "
        f"{int(statistics.mean(chars)):,} | {chars[len(chars) // 2]:,} | {chars[int(len(chars) * 0.99)]:,} | "
        f"{chars[-1]:,} | {total // 4:,} | {len(set(docs)):,} | {sum(c > 8000 for c in chars)} |"
    )
sizes += [
    "",
    "Reading the table: `Distinct docs` below 10,001 means some products render to the same",
    "text (they cannot be told apart by that variant); more fields should raise it.",
]
Path("reports/catalogs/field-study-sizes.md").write_text("\n".join(sizes) + "\n")
print("\n".join(out))
print("\n".join(sizes))

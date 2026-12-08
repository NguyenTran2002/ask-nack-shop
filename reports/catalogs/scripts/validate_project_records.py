"""Build the real 2020 records and check them against the quirks report's counts.

Run: uv run python reports/catalogs/scripts/validate_project_records.py [--sample N]
"""

import argparse
import collections
import re

import pandas as pd

from nackshop.catalogs.project import build_project_records

parser = argparse.ArgumentParser()
parser.add_argument("--sample", type=int, default=0, help="print N random records as JSON")
args = parser.parse_args()

raw = pd.read_parquet("data/raw/2020/0000.parquet")
before = raw.copy(deep=True)
records = build_project_records(raw)
pd.testing.assert_frame_equal(raw, before)

manifest = pd.read_csv("manifests/project-2020.csv")
by_id = {r.id: r for r in records}
n = len(records)
print("records", n, "| ids equal manifest", set(by_id) == set(manifest.product_id))
photo_mismatch = sum(
    (by_id[r.product_id].main_image_url or "")
    != (r.main_image_url if isinstance(r.main_image_url, str) else "")
    for r in manifest.itertuples()
)
print("main photo differs from manifest:", photo_mismatch)
print(
    "with price",
    sum(r.price is not None for r in records),
    "(report: 9,839 rows; one dup row dropped)",
)
print(
    "price range", sum(r.price is not None and r.price.low < r.price.high for r in records), "(229)"
)
print(
    "with age",
    sum(r.age is not None for r in records),
    "| age_raw (contradictory)",
    sum("age_raw" in r.extras for r in records),
    "(report: 5,972 rows, 11 contradictory)",
)
print("with category", sum(bool(r.category_path) for r in records), "(9,172 rows)")
print(
    "with about",
    sum(r.about is not None for r in records),
    "| boilerplate left",
    sum(bool(r.about and "Make sure this fits" in r.about) for r in records),
)
print("with specs", sum(r.specs is not None for r in records), "(8,370 rows)")
print(
    "with description",
    sum(r.description is not None for r in records),
    "| boilerplate left",
    sum(
        bool(
            r.description
            and ("Ship it!" in r.description or "show up to 2 reviews" in r.description)
        )
        for r in records
    ),
)
print("with main photo", sum(r.main_image_url is not None for r in records), "(9,989)")
for name in ("title", "about", "specs", "description"):
    values = [getattr(r, name) for r in records if getattr(r, name)]
    odd = sum(bool(re.search("[ ​]|  |&[a-z]+;|\\bnan\\b", v)) for v in values)
    print(f"{name}: odd characters left", odd)
print(
    "prices:",
    sorted(r.price.low for r in records if r.price)[:3],
    sorted(r.price.high for r in records if r.price)[-2:],
)
for pid, why in [("B0164GYRBG", "printed twice"), ("B07944PNH6", "range")]:
    if pid in by_id:
        print(why, by_id[pid].price)
print(
    "age forms",
    collections.Counter(
        r.age.raw.replace(" ", "")[:0] or ("up" if r.age.max_months is None else "range")
        for r in records
        if r.age
    ),
)
if args.sample:
    for r in pd.Series(records).sample(args.sample, random_state=3):
        print(r.model_dump_json(indent=1, exclude={"source_url"})[:1500])

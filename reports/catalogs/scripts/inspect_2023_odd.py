"""Show the contradictory 2023 ages and the one About with an odd character.

Run: uv run python reports/catalogs/scripts/inspect_2023_odd.py
"""

import gzip
import json
import re

import pandas as pd

from nackshop.catalogs.extended import build_extended_records

manifest = pd.read_csv("manifests/extended-2023.csv")
with gzip.open("data/raw/2023/extended-2023-raw.jsonl.gz", "rt", encoding="utf-8") as f:
    raw = [json.loads(line) for line in f]
records = build_extended_records(raw, manifest)
print("contradictory ages:", sorted(r.extras["age_raw"] for r in records if "age_raw" in r.extras))
odd = re.compile("[ ​]|  |</?[A-Za-z][^>]*>|\\bnan\\b")
for r in records:
    if r.about and (m := odd.search(r.about)):
        print(r.id, repr(r.about[max(0, m.start() - 40) : m.end() + 40]))
print("price extremes:", min(r.price.low for r in records), max(r.price.low for r in records))
print(
    "no-age examples with 'Age Range' detail:",
    sum(1 for item in raw if "Age Range (Description)" in item["details"]),
)

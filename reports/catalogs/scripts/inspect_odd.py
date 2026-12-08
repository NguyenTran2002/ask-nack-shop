"""Inspect expensive prices and leftover odd characters in cleaned descriptions.

Run: uv run python reports/catalogs/scripts/inspect_odd.py
"""

import re

import pandas as pd

from nackshop.catalogs.project import build_project_records

ODD = re.compile("[ ​]|  |&[a-z]+;|\\bnan\\b")
raw = pd.read_parquet("data/raw/2020/0000.parquet")
for r in build_project_records(raw):
    if r.price and r.price.high >= 5000:
        print(r.id, r.price.raw, r.title[:50])
    if r.description and (m := ODD.search(r.description)):
        print(r.id, repr(r.description[max(0, m.start() - 40) : m.end() + 40]))

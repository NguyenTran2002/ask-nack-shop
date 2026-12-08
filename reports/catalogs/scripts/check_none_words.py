"""Are the 'nan'/'None' words in rendered documents leaks, or words in the source text?

Run: uv run python reports/catalogs/scripts/check_none_words.py
"""

import re

import pandas as pd

from nackshop.catalogs.document import render_document
from nackshop.catalogs.project import build_project_records

WORD = re.compile(r"\bnan\b|\bNone\b", re.IGNORECASE)
raw = pd.read_parquet("data/raw/2020/0000.parquet")
raw_text = " ".join(v for v in raw.to_numpy().ravel() if isinstance(v, str))
print("raw source contains the word:", len(WORD.findall(raw_text)), "times")
leaks = 0
hits = 0
for r in build_project_records(raw):
    doc = render_document(r, None, ("title", "category", "about", "specs", "description", "price"))
    source = " ".join(
        [r.title, *r.category_path, r.about or "", r.specs or "", r.description or ""]
    )
    for m in WORD.finditer(doc):
        hits += 1
        if not WORD.search(source):
            leaks += 1
            print("LEAK", r.id, doc[max(0, m.start() - 30) : m.end() + 30])
print("documents with a match:", hits, "| leaks (word not in the record's own text):", leaks)

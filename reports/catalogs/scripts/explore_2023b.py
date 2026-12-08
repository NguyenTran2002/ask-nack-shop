"""2023 follow-ups: age values, details value types, description shapes, categories.

Run: uv run python reports/catalogs/scripts/explore_2023b.py
"""

import collections
import gzip
import json
import re

rows = [
    json.loads(line)
    for line in gzip.open("data/raw/2023/extended-2023-raw.jsonl.gz", "rt", encoding="utf-8")
]
for key in [
    "Manufacturer recommended age",
    "Our Recommended age",
    "Age Range (Description)",
    "Reading age",
]:
    vals = [r["details"][key] for r in rows if key in r["details"]]
    print(key, len(vals), collections.Counter(type(v).__name__ for v in vals))
    norm = collections.Counter(re.sub(r"\d+(?:\.\d+)?", "N", str(v)).lower() for v in vals)
    print("  forms", norm.most_common(14))
vt = collections.Counter(type(v).__name__ for r in rows for v in r["details"].values())
print("details value types", vt)
print(
    "dict-valued keys",
    collections.Counter(
        k for r in rows for k, v in r["details"].items() if isinstance(v, dict)
    ).most_common(3),
)
print(
    "list-valued keys",
    collections.Counter(
        k for r in rows for k, v in r["details"].items() if isinstance(v, list)
    ).most_common(3),
)
print("details empty", sum(not r["details"] for r in rows))
d = [r["description"] for r in rows]
print("description list len", collections.Counter(min(len(x), 4) for x in d))
print("description == [title]", sum(1 for r in rows if r["description"] == [r["title"]]))
print(
    "description elements all str",
    all(isinstance(e, str) for x in d for e in x),
    "| features all str",
    all(isinstance(e, str) for r in rows for e in r["features"]),
)
print(
    "description total chars: mean",
    sum(len(" ".join(x)) for x in d) // len(d),
    "max",
    max(len(" ".join(x)) for x in d),
)
print("features count dist", collections.Counter(min(len(r["features"]), 8) for r in rows))
print(
    "categories vs main_category: first cat equals main",
    sum(1 for r in rows if r["categories"] and r["categories"][0] == r["main_category"]),
    "of",
    sum(1 for r in rows if r["categories"]),
)
print(
    "example cats",
    [r["categories"] for r in rows[::15000]],
    [r["main_category"] for r in rows[::15000]],
)
print(
    "no categories and no main",
    sum(1 for r in rows if not r["categories"] and not r["main_category"]),
)
print("categories with '&amp;'", sum(1 for r in rows for c in r["categories"] if "&amp;" in c))
ent = collections.Counter(
    m
    for r in rows
    for t in r["features"] + r["description"] + [r["title"]]
    for m in re.findall(r"&[a-z#0-9]+;", t)
)
print("entities", ent.most_common(8))
print(
    "tags",
    sum(
        1
        for r in rows
        for t in r["features"] + r["description"]
        if re.search(r"</?[a-z]+[^>]*>", t)
    ),
)
print(
    "zero-width / nbsp in features+desc",
    sum(1 for r in rows for t in r["features"] + r["description"] if re.search("[ ​]", t)),
)
print(
    "title len max",
    max(len(r["title"]) for r in rows),
    "| title with leading/trailing space",
    sum(r["title"] != r["title"].strip() for r in rows),
)
print(
    "store forms",
    collections.Counter(r["store"] for r in rows).most_common(5),
    "| blank-ish",
    [r["store"] for r in rows if isinstance(r["store"], str) and not r["store"].strip()][:3],
)
print(
    "price > 1000",
    sum(r["price"] > 1000 for r in rows),
    "| price<1",
    sum(r["price"] < 1 for r in rows),
)
print(
    "subtitle/author sample",
    [(r.get("subtitle"), r.get("author")) for r in rows if "author" in r][:2],
)

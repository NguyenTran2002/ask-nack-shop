"""Fourth pass: what is inside Technical Details, and spec text forms (read-only).

Run: uv run python reports/catalogs/scripts/quirks_measure4.py
"""

import collections
import re

import pandas as pd

df = pd.read_parquet("data/raw/2020/0000.parquet")
td = df["Technical Details"].dropna()

for needle in ["Go to your orders", "show up to"]:
    sub = td[td.str.contains(needle, regex=False)]
    print("\n###", needle, len(sub))
    for i in sub.sample(2, random_state=7).index:
        print(i, repr(td[i][:700]))

# repeated sentence fragments: the most common first 60 chars of each ' | ' segment
seg = collections.Counter(x.strip()[:70] for t in td for x in t.split(" | "))
print("\ncommon segments:", [(k, v) for k, v in seg.most_common(8)])

# the fixed scraped-UI strings
for pat in [
    r"Go to your orders and start the return Select the ship method Ship it!",
    r"Go to Your Orders to start the return Print the return shipping label Ship it!",
    r"show up to 2 reviews by default",
    r"Product Description",
    r"From the Manufacturer",
    r"Read more",
    r"Previous page|Next page",
]:
    print(repr(pat), td.str.contains(pat, regex=True).sum())

# after removing the two return boilerplates, how many tech fields are empty?
clean = td.str.replace(
    r"Go to [Yy]our [Oo]rders (?:and|to) start the return[^|]*?Ship it!", "", regex=True
)
clean = clean.str.replace(r"\|\s*", "", regex=True).str.strip()
print("empty after removing return boilerplate:", (clean == "").sum())
print("avg len before/after:", int(td.str.len().mean()), int(clean.str.len().mean()))
# tech vs. about duplication
ab = df["About Product"]
dup = sum(
    1
    for t, a in zip(df["Technical Details"], ab, strict=False)
    if isinstance(t, str) and isinstance(a, str) and len(a) > 40 and a.split(" | ")[-1][:40] in t
)
print("about's last bullet appears inside tech:", dup)
# spec: all keys normalized, with counts
s = df["Product Specification"].dropna()
keys = collections.Counter(
    re.sub(r"\s+", "", k).lower() for x in s for k in re.findall(r"(?:^|\|)\s*([^|:]{1,60}?):", x)
)
print("\nnormalized spec keys:", keys.most_common(14))
# rank segments
print("rank examples:", [seg_ for x in s.head(400) for seg_ in x.split("|") if "#" in seg_][:3])
# manufacturer recommended age rows where Technical Details also mentions age
print(
    "rows: spec, tech, about present:",
    df["Product Specification"].notna().sum(),
    df["Technical Details"].notna().sum(),
    df["About Product"].notna().sum(),
)
print(
    "rows with none of about/spec/tech:",
    (
        df["About Product"].isna()
        & df["Product Specification"].isna()
        & df["Technical Details"].isna()
    ).sum(),
)

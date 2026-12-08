"""Third pass: follow-ups on odd findings (read-only).

Run: uv run python reports/catalogs/scripts/quirks_measure3.py
"""

import re

import pandas as pd

from nackshop.contracts.ids import product_id_from_url

df = pd.read_parquet("data/raw/2020/0000.parquet")
s = df["Product Specification"]
p = df["Selling Price"]

# age with min > max
age = s.str.extract(r"Manufacturer\s*recommended\s*age:\s*([^|]*)", flags=re.I)[0].str.strip()
for x in age.dropna().unique():
    m = re.match(r"^(\d+)(months?|years?)?-(\d+)(months?|years?)$", x.replace(" ", ""))
    if m:
        a, au, b, bu = m.groups()
        au = au or bu
        lo = int(a) * (12 if au.startswith("year") else 1)
        hi = int(b) * (12 if bu.startswith("year") else 1)
        if lo > hi:
            print("age min>max:", x, "->", lo, hi, "rows", int((age == x).sum()))
# unit-less lower bound: "4-12years" lower bound inherits the unit; "36months-15years" ok
print(
    "age forms with month on one side only:",
    age.dropna()[age.dropna().str.contains("month") & ~age.dropna().str.contains("year")].unique()[
        :8
    ],
)
print(
    "age 'N-Nyears' where lower > 18:",
    [
        x
        for x in age.dropna().unique()
        if re.match(r"^\d+-\d+years$", x) and int(x.split("-")[0]) > 18
    ],
)

# price printed twice but different
for x in p.dropna():
    m = re.fullmatch(r"\$([\d,.]+) \$ ?([\d ,.]+)", x)
    if m and re.sub(r"\D", "", m.group(1)) != re.sub(r"\D", "", m.group(2)):
        print("price twice mismatch:", repr(x))
# "$ 12 63" forms
print("dollars-space-cents only:", p[p.str.fullmatch(r"\$ \d+ \d\d", na=False)].tolist())
print(
    "'from N sellers':",
    p.str.startswith("from ", na=False).sum(),
    "| 'Currently unavailable':",
    p.str.startswith("Currently", na=False).sum(),
)
print(
    "price >= 1000:",
    (
        p.str.replace(r"[$,]", "", regex=True).str.fullmatch(r"\d+\.?\d*", na=False)
        & (pd.to_numeric(p.str.replace(r"[$,]", "", regex=True), errors="coerce") >= 1000)
    ).sum(),
)
top = (
    pd.to_numeric(p.str.replace(r"[$,]", "", regex=True), errors="coerce")
    .sort_values(ascending=False)
    .head(3)
)
print("top prices:", [(i, df.loc[i, "Product Name"][:50], p[i]) for i in top.index])

# spec ASIN differs from URL ASIN
rows = []
for i, (x, u) in enumerate(zip(s, df["Product Url"], strict=False)):
    if isinstance(x, str):
        m = re.search(r"ASIN:\s*([A-Z0-9]{10})", x)
        if m and m.group(1) != product_id_from_url(u):
            rows.append((i, m.group(1), product_id_from_url(u)))
print("ASIN differs:", len(rows), rows[:3])
inv = sum(
    1 for i, a, b in rows if isinstance(df.loc[i, "Variants"], str) and a in df.loc[i, "Variants"]
)
print("  of which the spec ASIN is among Variants:", inv)

# model number differences
specmn = s.str.extract(r"(?:Item\s*model\s*number|Itemmodelnumber):\s*([^|]*)")[0].str.strip()
c2 = pd.DataFrame({"col": df["Model Number"], "spec": specmn}).dropna()
d = c2[c2.col.str.replace(" ", "") != c2.spec.str.replace(" ", "")]
print("model number differs:", d.head(5).values.tolist())

# Title lengths, truncation
t = df["Product Name"]
print(
    "titles at exactly 200 chars:",
    (t.str.len() == 200).sum(),
    "| >=190",
    (t.str.len() >= 190).sum(),
    "| longest end:",
    t[t.str.len().idxmax()][-40:],
)
print("shortest titles:", t[t.str.len() < 8].tolist()[:5])
print("titles starting with a quote char:", t.str.startswith('"').sum())

# category: depth, multiple spec forms
cat = df["Category"]
print(
    "category contains '&amp;':",
    cat.str.contains("&amp;", na=False).sum(),
    "| 'Toys & Games' variants with trailing space",
    cat.str.contains(r"\s\|\s*$", na=False).sum(),
)

# about: tiny / large
a = df["About Product"].dropna()
print(
    "about < 30 chars:",
    (a.str.len() < 30).sum(),
    a[a.str.len() < 30].head(3).tolist(),
    "| > 2000:",
    (a.str.len() > 2000).sum(),
    "| max",
    a.str.len().max(),
)
print(
    "about missing and tech present:",
    (df["About Product"].isna() & df["Technical Details"].notna()).sum(),
    "| about missing and spec missing",
    (df["About Product"].isna() & s.isna()).sum(),
)
# tech details after removing boilerplate: leftover length
td = df["Technical Details"].dropna()
bp = td.str.startswith(("Go to your orders", "Go to Your Orders", "show up to"))
print(
    "tech boilerplate-start:",
    bp.sum(),
    "| other:",
    (~bp).sum(),
    "| other sample:",
    td[~bp].sample(3, random_state=5).str[:120].tolist(),
)
print("tech len pcts:", td.str.len().describe(percentiles=[0.5, 0.9, 0.99]).round(0).to_dict())

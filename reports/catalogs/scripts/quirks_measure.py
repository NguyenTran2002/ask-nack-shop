"""Measure 2020 raw-data quirks (read-only).

Run: uv run python reports/catalogs/scripts/quirks_measure.py
"""

import collections
import re

import pandas as pd

from nackshop.contracts.ids import (
    PLACEHOLDER_IMAGE_URLS,
    main_image_url,
    product_id_from_url,
    split_image_field,
)

df = pd.read_parquet("data/raw/2020/0000.parquet")
N = len(df)


def show(title, s, n=3, w=160):
    print(f"\n## {title}: {len(s)}")
    for i, v in list(s.items())[:n]:
        print(f"  row {i}: {str(v)[:w]!r}")


# --- ids
ids = df["Product Url"].map(product_id_from_url)
print(
    "rows",
    N,
    "| id none",
    ids.isna().sum(),
    "| unique",
    ids.nunique(),
    "| uniq id unique",
    df["Uniq Id"].nunique(),
)
dup = ids[ids.duplicated(keep=False)]
print("dup ids:", dict(collections.Counter(dup)), list(dup.index))
print(
    "Uniq Id dups",
    df["Uniq Id"].duplicated().sum(),
    "| url not amazon.com/dp",
    (~df["Product Url"].str.contains("/dp/")).sum(),
)
# fully duplicate rows
print("fully identical rows:", df.duplicated().sum())
print(
    "dup-row compare:",
    [
        (i, df.loc[i, "Product Name"][:50], df.loc[i, "Selling Price"], df.loc[i, "Category"])
        for i in dup.index
    ],
)
# --- title
t = df["Product Name"]
print(
    "\ntitle empty/blank",
    (t.str.strip() == "").sum(),
    "| len>=200",
    (t.str.len() >= 200).sum(),
    "| leading/trailing ws",
    (t != t.str.strip()).sum(),
    "| double spaces",
    t.str.contains("  ").sum(),
)
print(
    "non-ascii chars in title:",
    t.str.contains(r"[^\x00-\x7f]").sum(),
    collections.Counter(c for x in t for c in x if ord(c) > 127).most_common(12),
)
print("html entities in title", t.str.contains(r"&(amp|quot|#\d+|lt|gt);").sum())
show("entities", t[t.str.contains(r"&(amp|quot|#\d+|lt|gt);")])
print("dup titles", t.duplicated().sum())
# --- price
p = df["Selling Price"]
single = p.str.fullmatch(r"\$[\d,]+(\.\d+)?", na=False)
rng = p.str.fullmatch(r"\$[\d,]+(\.\d+)?\s*-\s*\$[\d,]+(\.\d+)?", na=False)
miss = p.isna()
other = ~(single | rng | miss)
print(f"\nprice single {single.sum()} range {rng.sum()} missing {miss.sum()} other {other.sum()}")
show("price other", p[other], 8, 200)
print(
    "other categories:",
    collections.Counter(
        "total"
        if "Total" in x
        else "twice"
        if len(re.findall(r"\$", x)) >= 2 and "{" not in x
        else "css"
        if "{" in x or "css" in x.lower()
        else "other"
        for x in p[other]
    ),
)
num = p[single].str.replace(r"[$,]", "", regex=True).astype(float)
print(
    "single: <1:",
    (num < 1).sum(),
    list(p[single][num < 1])[:5],
    "max",
    num.max(),
    p[single][num.idxmax()],
    "| 0 price",
    (num == 0).sum(),
)
print(
    "under $1 rows:",
    [(i, df.loc[i, "Product Name"][:40], df.loc[i, "Selling Price"]) for i in num[num < 1].index],
)
print(
    "price w/ comma:",
    p.str.contains(",", na=False).sum(),
    "| non-$ currency chars",
    p.str.contains(r"[£€¥]", na=False).sum(),
)
rr = p[rng].str.findall(r"[\d,]+\.?\d*").map(lambda x: [float(y.replace(",", "")) for y in x])
print(
    "range low>=high:",
    sum(1 for a in rr if a[0] >= a[1]),
    "| range equal:",
    sum(1 for a in rr if a[0] == a[1]),
)
# --- category
c = df["Category"]
paths = c.dropna().str.split(r"\s*\|\s*")
depth = paths.map(len)
print(
    "\ncategory present",
    c.notna().sum(),
    "| depth dist",
    dict(sorted(collections.Counter(depth).items())),
)
leaf = paths.map(lambda x: x[-1])
print("distinct leaves", leaf.nunique(), "| top leaves", leaf.value_counts().head(8).to_dict())
print("distinct top levels", paths.map(lambda x: x[0]).value_counts().to_dict())
print(
    "empty segments",
    sum(any(s.strip() == "" for s in x) for x in paths),
    "| '&amp;'",
    c.str.contains("&amp;", na=False).sum(),
    "| empty-string category",
    (c == "").sum(),
)
print(
    "same leaf different parents (ambiguous leaf):",
    sum(
        1
        for k, v in pd.Series(list(zip(leaf, paths.map(lambda x: tuple(x[:-1])), strict=False)))
        .groupby(lambda i: None)
        .__iter__()
    )
    if False
    else (
        pd.DataFrame({"leaf": leaf, "par": paths.map(lambda x: tuple(x[:-1]))})
        .groupby("leaf")["par"]
        .nunique()
        > 1
    ).sum(),
)
vague = ["Accessories", "Other", "Parts", "Supplies"]
print("vague:", {v: int((leaf == v).sum()) for v in vague})
# --- about
a = df["About Product"]
print(
    "\nabout missing",
    a.isna().sum(),
    "| boilerplate 'Make sure this fits'",
    a.str.contains("Make sure this fits", na=False).sum(),
    "| as first bullet",
    a.str.startswith("Make sure this fits by entering your model number.", na=False).sum(),
)
print(
    "about segments sep ' | ' count mean",
    a.dropna().str.count(r"\|").mean().round(1),
    "| len>2000",
    (a.str.len() > 2000).sum(),
)
show("about samples", a.dropna().sample(2, random_state=1), 2, 400)
print(
    "about contains html tags",
    a.str.contains(r"<[a-z/][^>]*>", na=False).sum(),
    "| &amp; entities",
    a.str.contains(r"&[a-z]+;|&#\d+;", na=False).sum(),
    "| non-ascii",
    a.str.contains(r"[^\x00-\x7f]", na=False).sum(),
)
print(
    "about odd chars",
    collections.Counter(ch for x in a.dropna() for ch in x if ord(ch) > 127).most_common(12),
)
print(
    "about != strip",
    (a.dropna() != a.dropna().str.strip()).sum(),
    "| empty string",
    (a == "").sum(),
)
# --- spec
s = df["Product Specification"]
print("\nspec present", s.notna().sum())
show("spec samples", s.dropna().sample(3, random_state=2), 3, 400)
keys = collections.Counter(
    k for x in s.dropna() for k in re.findall(r"(?:^|\|)\s*([^|:]{1,60}?):", x)
)
print("spec top keys", keys.most_common(25))
age = s.str.extract(r"Manufacturer recommended age:\s*([^|]*)", flags=re.I)[0]
print("age rows", age.notna().sum())
print(age.dropna().str.strip().value_counts().head(25).to_dict())
print(
    "spec has 'Manufacturer recommended age' case variants:",
    s.str.contains(r"manufacturer.{0,5}recommended.{0,5}age", case=False, na=False).sum(),
)
# --- tech details
td = df["Technical Details"]
print(
    "\ntech present",
    td.notna().sum(),
    "| avg len",
    td.str.len().mean().round(0),
    "| >5000",
    (td.str.len() > 5000).sum(),
)
show("tech samples", td.dropna().sample(2, random_state=3), 2, 400)
print(
    "tech has 'Manufacturer recommended age'",
    td.str.contains("anufacturer recommended age", na=False).sum(),
)
# --- other columns
for col in [
    "Upc Ean Code",
    "Model Number",
    "Shipping Weight",
    "Product Dimensions",
    "Variants",
    "Is Amazon Seller",
]:
    x = df[col]
    print(f"\n{col}: present {x.notna().sum()} distinct {x.nunique()}")
    print("  ", x.dropna().head(3).str[:120].tolist())
print(df["Is Amazon Seller"].value_counts().to_dict())
print(
    "Variants count dist:",
    df["Variants"].dropna().str.count(r"\|").add(1).describe().round(1).to_dict(),
)
# --- images
imgs = df["Image"].map(split_image_field)
main = imgs.map(main_image_url)
print(
    "\nimage rows with none:",
    (imgs.map(len) == 0).sum(),
    "| main photo present",
    main.notna().sum(),
    "| distinct main",
    main.nunique(),
)
print(
    "placeholder pixel rows",
    imgs.map(lambda u: any("transparent-pixel" in x for x in u)).sum(),
    "| last-only",
    imgs.map(lambda u: bool(u) and "transparent-pixel" in u[-1]).sum(),
)
print(
    "no-image-available pic rows",
    imgs.map(lambda u: any("01RmK" in x for x in u)).sum(),
    "| only image",
    imgs.map(lambda u: len(u) == 1 and "01RmK" in u[0]).sum(),
)
allu = [u for urls in imgs for u in urls]
print(
    "G urls (non-pixel)",
    sum(1 for u in allu if "/images/G/" in u and "transparent-pixel" not in u),
    "| I urls non placeholder",
    sum(1 for u in allu if "/images/I/" in u and u not in PLACEHOLDER_IMAGE_URLS),
)
print("host dist", collections.Counter(re.match(r"https?://([^/]+)", u).group(1) for u in allu))
print("ext dist", collections.Counter(u.rsplit(".", 1)[-1] for u in allu))
print("%2B urls (main)", main.dropna().str.contains("%2B").sum())
print(
    "photo count dist",
    imgs.map(lambda u: len([x for x in u if "/images/I/" in x and x not in PLACEHOLDER_IMAGE_URLS]))
    .value_counts()
    .sort_index()
    .to_dict(),
)
# --- manifest crosscheck
m = pd.read_csv("manifests/project-2020.csv")
mine = pd.DataFrame(
    {"product_id": ids, "source_row": range(N), "main_image_url": main}
).drop_duplicates("product_id")
print(
    "\nmanifest rows",
    len(m),
    "mine",
    len(mine),
    "| id sets equal",
    set(m.product_id) == set(mine.product_id.dropna()),
)
j = m.merge(mine, on="product_id", suffixes=("_m", "_r"))
print(
    "source_row mismatch",
    (j.source_row_m != j.source_row_r).sum(),
    "| photo mismatch",
    (j.main_image_url_m.fillna("") != j.main_image_url_r.fillna("")).sum(),
)

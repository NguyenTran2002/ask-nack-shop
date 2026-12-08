"""Second pass: age patterns, price 'other' forms, spec key spacing, misc. (read-only)

Run: uv run python reports/catalogs/scripts/quirks_measure2.py
"""

import collections
import re

import pandas as pd

from nackshop.contracts.ids import main_image_url, product_id_from_url, split_image_field

df = pd.read_parquet("data/raw/2020/0000.parquet")
s = df["Product Specification"]
p = df["Selling Price"]

# ---- age
age = s.str.extract(r"Manufacturer\s*recommended\s*age:\s*([^|]*)", flags=re.I)[0].str.strip()
print("age rows", age.notna().sum(), "distinct", age.nunique())
norm = age.dropna().str.replace(r"\d+", "N", regex=True)
print(norm.value_counts().to_dict())


def parse(x):
    x = x.replace(" ", "").lower()
    m = re.match(
        r"^(\d+(?:\.\d+)?)(months?|years?)?(?:-(\d+(?:\.\d+)?)(months?|years?))?(andup)?$", x
    )
    if not m:
        return None
    a, au, b, bu, up = m.groups()
    au = au or bu

    def f(v, u):
        return round(float(v) * (12 if u.startswith("year") else 1))

    return (f(a, au), f(b, bu) if b else None, bool(up))


pr = age.dropna().map(parse)
print("parsed", pr.notna().sum(), "| unparsed", pr.isna().sum())
print("unparsed examples", age.dropna()[pr.isna()].value_counts().head(10).to_dict())
print("min>max", sum(1 for v in pr.dropna() if v[1] is not None and v[0] > v[1]))
print("examples:", age.dropna().drop_duplicates().sample(8, random_state=0).tolist())
print(
    "min months set",
    sorted({v[0] for v in pr.dropna()})[:6],
    "max months",
    sorted({v[1] for v in pr.dropna() if v[1]})[-5:],
)
print(
    "closed single w/o 'andup'",
    [a for a, v in zip(age.dropna(), pr.dropna(), strict=False) if v[1] is None and not v[2]][:5],
)
noage = df[age.isna()]
tm = noage["Product Name"].str.contains(
    r"ages?\s*\d|\d+\s*\+|\d+\s*(?:years?|yrs?|months?)", case=False
)
print(
    "no spec age:",
    len(noage),
    "| title mentions an age:",
    tm.sum(),
    noage["Product Name"][tm].head(3).tolist(),
)


# ---- price other forms
other = p[p.notna() & ~p.str.fullmatch(r"\$[\d,]+(\.\d+)?(\s*-\s*\$[\d,]+(\.\d+)?)?", na=False)]


def kind(x):
    if x.startswith("Total price"):
        return "Total price: (no number)"
    if "{" in x:
        return "sale+list + scraped CSS"
    if re.fullmatch(r"\$[\d,.]+ \$ ?[\d ,.]+", x):
        return "price printed twice"
    return "other"


k = other.map(kind)
print("\nprice other kinds", dict(collections.Counter(k)))
print("kind=other:", other[k == "other"].tolist())
tw = other[k == "price printed twice"]
ok = 0
for x in tw:
    first = re.match(r"\$([\d,]+\.\d\d)", x).group(1)
    ok += re.sub(r"\D", "", x.split(" ", 1)[1]) == re.sub(r"\D", "", first)
print("twice: second copy equals first:", ok, "of", len(tw), "e.g.", tw.head(3).tolist())
css = other[k == "sale+list + scraped CSS"]
print("css prefix examples:", [x[:30] for x in css.head(4)])
print(
    "usable number (single/range/twice/css):",
    len(df) - p.isna().sum() - (p == "Total price:").sum() - (k == "other").sum(),
)

# ---- spec key spacing
print(
    "\nspec 'Shipping Weight:' spaced",
    s.str.contains("Shipping Weight:", na=False).sum(),
    "| squeezed",
    s.str.contains("ShippingWeight:", na=False).sum(),
)
print(
    "both in one row",
    (
        s.str.contains("Shipping Weight:", na=False) & s.str.contains("ShippingWeight:", na=False)
    ).sum(),
)
print("spec rank '#N in'", s.str.contains(r"#\s*[\d,]+\s+in", na=False).sum())
print(
    "spec segments without a colon",
    sum(1 for x in s.dropna() for seg in x.split("|") if seg.strip() and ":" not in seg),
)
mm = 0
for x, u in zip(s, df["Product Url"], strict=False):
    if isinstance(x, str):
        m = re.search(r"ASIN:\s*([A-Z0-9]{10})", x)
        mm += bool(m) and m.group(1) != product_id_from_url(u)
print("spec ASIN differs from URL ASIN", mm)
sw = df["Shipping Weight"].str.replace(" ", "")
specsw = s.str.extract(r"Shipping\s*Weight:\s*([\d.]+\s*\w+)")[0].str.replace(" ", "")
cmp = pd.DataFrame({"col": sw, "spec": specsw}).dropna()
print(
    "ShippingWeight col vs spec: both",
    len(cmp),
    "differ",
    (cmp.col != cmp.spec).sum(),
    cmp[cmp.col != cmp.spec].head(3).values.tolist(),
)
specmn = s.str.extract(r"(?:Item\s*model\s*number|Itemmodelnumber):\s*([^|]*)")[0].str.strip()
c2 = pd.DataFrame({"col": df["Model Number"], "spec": specmn}).dropna()
print(
    "Model Number col vs spec: both",
    len(c2),
    "differ",
    (c2.col.str.replace(" ", "") != c2.spec.str.replace(" ", "")).sum(),
)

# ---- technical details
td = df["Technical Details"]
print("\ntech starts:", td.dropna().str[:25].value_counts().head(5).to_dict())
for needle in [
    "Product Description",
    "From the Manufacturer",
    "show up to",
    "Go to your orders",
    "Color:",
    "Size:",
]:
    print("  tech contains", repr(needle), td.str.contains(needle, regex=False, na=False).sum())
print("tech identical to about", (td == df["About Product"]).sum())

# ---- text hygiene
for col in ["Product Name", "About Product", "Technical Details"]:
    x = df[col].dropna()
    print(
        col,
        "| zero-width",
        x.str.contains("​").sum(),
        "| NBSP",
        x.str.contains("\xa0").sum(),
        "| stars/bullets",
        x.str.contains(r"[★•●■]").sum(),
        "| control",
        x.str.contains(r"[\x00-\x08\x0b-\x1f]").sum(),
        "| mojibake",
        x.str.contains(r"Ã|â€").sum(),
        "| newlines",
        x.str.contains("\n").sum(),
    )
a = df["About Product"].dropna()
bp = "Make sure this fits by entering your model number."
print("about == boilerplate only", (a.str.strip() == bp).sum())
print("about first bullets", a.str.split(r" \| ").str[0].value_counts().head(4).to_dict())
print(
    "about strip!=",
    (a != a.str.strip()).sum(),
    "| &amp;",
    a[a.str.contains(r"&[a-z]+;", regex=True)].str.extract(r"(.{20}&[a-z]+;.{10})")[0].tolist(),
)

# ---- category
c = df["Category"].dropna().str.split(r"\s*\|\s*")
tl = c.str[0]
print("\n'Remote...' top levels", tl[tl.str.startswith("Remote")].value_counts().to_dict())
unc = df[df.Category.isna()]
print(
    "uncategorized:",
    len(unc),
    "with price",
    unc["Selling Price"].notna().sum(),
    unc["Product Name"].head(3).str[:60].tolist(),
)
print(
    "Accessories parents",
    collections.Counter(tuple(x[:-1]) for x in c if x[-1] == "Accessories").most_common(3),
)
print("Toys & Games share of all rows", round((tl == "Toys & Games").sum() / len(df), 3))
dd = pd.DataFrame({"leaf": c.str[-1], "par": c.map(lambda x: tuple(x[:-1]))})
amb = dd.groupby("leaf")["par"].nunique()
print(
    "leaves under >1 parent path:",
    (amb > 1).sum(),
    amb.sort_values(ascending=False).head(4).to_dict(),
)

# ---- other columns
print(
    "\nIs Amazon Seller N",
    (df["Is Amazon Seller"] == "N").sum(),
    "| UPC multi-code",
    df["Upc Ean Code"].str.contains(" ", na=False).sum(),
    "of",
    df["Upc Ean Code"].notna().sum(),
)
v = df["Variants"]
print(
    "Variants present",
    v.notna().sum(),
    "| includes own ASIN",
    sum(
        1
        for a_, u in zip(v, df["Product Url"], strict=False)
        if isinstance(a_, str) and product_id_from_url(u) in a_
    ),
)
d = df["Product Dimensions"]
print(
    "Product Dimensions present",
    d.notna().sum(),
    "of which also a weight",
    d.str.contains("pounds|ounces", na=False).sum(),
)
print(
    "titles dup",
    df["Product Name"].duplicated().sum(),
    "| title dup but different id",
    (df.groupby("Product Name")["Product Url"].nunique() > 1).sum(),
)

# ---- photos / %2B
imgs = df["Image"].map(split_image_field)
main = imgs.map(main_image_url)
dedup = ~df["Product Url"].map(product_id_from_url).duplicated()
print(
    "\n%2B in any URL (rows)",
    imgs.map(lambda u: any("%2B" in x for x in u)).sum(),
    "| in main URL (deduped products)",
    main[dedup].dropna().str.contains("%2B").sum(),
)
print("products with a main photo (deduped)", main[dedup].notna().sum())
nm = main[dedup].isna()
print(
    "no main photo", nm.sum(), "| titles", df["Product Name"][dedup][nm].head(3).str[:50].tolist()
)
mt = main[dedup].dropna()
shared = mt[mt.duplicated(keep=False)]
print("products sharing a main photo URL with another", len(shared), "distinct urls", mt.nunique())

"""Which 2020 titles hold an HTML entity such as &quot (quirks report, section 3).

Run: uv run python reports/catalogs/scripts/check_entities_row.py
"""

import pandas as pd

raw = pd.read_parquet("data/raw/2020/0000.parquet")
hits = raw[raw["Product Name"].str.contains(r"&[a-zA-Z]+;?", regex=True, na=False)]
for index, row in hits.iterrows():
    print(index, repr(row["Product Name"][:100]))
ages = raw["Product Specification"].str.extract(
    r"recommended\s*age:\s*(\d+)\s*years\s*and\s*up", flags=2
)[0]
print("rows with an age floor of 20 years or more:")
for index in ages[pd.to_numeric(ages) >= 20].index:
    print(index, raw.loc[index, "Product Url"].split("/dp/")[1][:10], ages[index])

import pandas as pd

df = pd.read_parquet("data/raw/2020/0000.parquet")
print(df.shape)
print(df.dtypes)
print(df.isna().sum())
for c in df.columns:
    print(
        "==",
        c,
        "| avg len",
        df[c].dropna().astype(str).str.len().mean().round(1),
        "| max",
        df[c].dropna().astype(str).str.len().max(),
    )
    print(repr(df[c].dropna().iloc[0])[:300])

"""Pick the 200 out-of-catalog products for the relevance-floor study (`cutoff.md`).

25 products from each of eight 2023 departments that a toy-centred 2020 store does not carry,
drawn with a fixed seed among the products whose photo is downloaded. Writes
data/heldout/outofcatalog-ids.txt. Run from the repo root:
    uv run reports/retrieval/scripts/out_of_catalog_ids.py
"""

from pathlib import Path

import pandas as pd

DEPARTMENTS = [
    "Electronics",
    "Tools_and_Home_Improvement",
    "Automotive",
    "Grocery_and_Gourmet_Food",
    "Beauty_and_Personal_Care",
    "Health_and_Household",
    "Appliances",
    "Musical_Instruments",
]
PER_DEPARTMENT = 25
OUT = Path("data/heldout/outofcatalog-ids.txt")


def main() -> None:
    manifest = pd.read_csv("manifests/extended-2023.csv")
    have = {p.stem for p in Path("data/images/extended").glob("*.jpg")}
    ids: list[str] = []
    for department in DEPARTMENTS:
        pool = manifest[(manifest.department == department) & manifest.product_id.isin(have)]
        ids += list(pool.sample(PER_DEPARTMENT, random_state=0).product_id)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(sorted(ids)) + "\n")
    print(f"{len(ids)} products in {len(DEPARTMENTS)} departments -> {OUT}")


if __name__ == "__main__":
    main()

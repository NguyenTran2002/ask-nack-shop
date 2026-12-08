# 2023 extended records: data-quality counts

Built from `data/raw/2023/extended-2023-raw.jsonl.gz` and `manifests/extended-2023.csv` by
`build_extended_records` (75,000 records, 7.0 s). Reproduce:
`uv run python reports/catalogs/scripts/validate_extended_records.py`.

## Fields

| Field | Records | Share |
| --- | ---: | ---: |
| category | 75,000 | 100.0% |
| price | 75,000 | 100.0% |
| age | 4,240 | 5.7% |
| brand | 74,556 | 99.4% |
| rating | 75,000 | 100.0% |
| about | 73,474 | 98.0% |
| specs | 74,516 | 99.4% |
| description | 35,024 | 46.7% |
| main photo | 75,000 | 100.0% |

## Departments (from the manifest)

| Department | Records |
| --- | ---: |
| Clothing_Shoes_and_Jewelry | 11,250 |
| Home_and_Kitchen | 10,566 |
| Health_and_Household | 6,116 |
| Beauty_and_Personal_Care | 5,718 |
| Electronics | 5,191 |
| Tools_and_Home_Improvement | 4,669 |
| Toys_and_Games | 4,424 |
| Sports_and_Outdoors | 3,604 |
| Grocery_and_Gourmet_Food | 3,109 |
| Office_Products | 2,707 |
| Automotive | 2,625 |
| Pet_Supplies | 2,622 |
| Patio_Lawn_and_Garden | 2,585 |
| Cell_Phones_and_Accessories | 2,578 |
| Arts_Crafts_and_Sewing | 1,980 |
| Baby_Products | 1,313 |
| Industrial_and_Scientific | 943 |
| All_Beauty | 500 |
| Amazon_Fashion | 500 |
| Appliances | 500 |
| Handmade_Products | 500 |
| Health_and_Personal_Care | 500 |
| Musical_Instruments | 500 |

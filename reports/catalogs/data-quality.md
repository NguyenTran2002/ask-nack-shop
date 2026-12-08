# Data quality: coverage and parse rates, both catalogs

Reproduce: `uv run python reports/catalogs/scripts/data_quality.py`. Records are built by
`build_project_records` and `build_extended_records` from the pinned raw files.

## Coverage: products with each field

| Field | 2020 project catalog | 2023 extended range |
| --- | ---: | ---: |
| title | 10,001 / 10,001 (100.0%) | 75,000 / 75,000 (100.0%) |
| category path | 9,171 / 10,001 (91.7%) | 75,000 / 75,000 (100.0%) |
| price | 9,838 / 10,001 (98.4%) | 75,000 / 75,000 (100.0%) |
| age | 5,960 / 10,001 (59.6%) | 4,240 / 75,000 (5.7%) |
| brand | 0 / 10,001 (0.0%) | 74,556 / 75,000 (99.4%) |
| rating and count | 0 / 10,001 (0.0%) | 75,000 / 75,000 (100.0%) |
| about | 9,728 / 10,001 (97.3%) | 73,474 / 75,000 (98.0%) |
| specs | 8,369 / 10,001 (83.7%) | 74,516 / 75,000 (99.4%) |
| description | 8,765 / 10,001 (87.6%) | 35,024 / 75,000 (46.7%) |
| main photo | 9,989 / 10,001 (99.9%) | 75,000 / 75,000 (100.0%) |

## Parse rates: source text present vs turned into a typed value

| Field | Source text present | Parsed | Not parsed |
| --- | ---: | ---: | --- |
| 2020 price | 9,894 | 9,838 / 9,894 (99.4%) | no amount in the text ("Total price:", "from 2 sellers", ...) |
| 2020 age | 5,971 | 5,960 / 5,971 (99.8%) | 11 contradictory (text kept in `extras["age_raw"]`) |
| 2023 price | 75,000 | 75,000 / 75,000 (100.0%) | none |
| 2023 age | 4,252 | 4,240 / 4,252 (99.7%) | 12 contradictory (kept in `extras["age_raw"]`) |

## Photos and the image cache

- Cache paths follow `data/images/project/<id>.jpg` and `data/images/extended/<id>.jpg`; all 85,001 of 85,001 product ids give a valid, safe path (`image_path`).
- Products with a main photo URL: 2020 9,989 / 10,001 (99.9%); 2023 75,000 / 75,000 (100.0%).
- Distinct 2020 main-photo URLs: 9,924; distinct 2023: 72,670 (products that share a photo are mostly colour or size variants).
- The 2020 colour table covers 9,962 products (9,760 with a primary colour).

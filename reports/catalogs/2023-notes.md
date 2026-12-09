# 2023 extended range: conversion rules and findings

Source: `data/raw/2023/extended-2023-raw.jsonl.gz` (75,000 `meta_*` records, sha256 verified) and
`manifests/extended-2023.csv`. Counts per field are in `2023-data-quality.md`
(`uv run python reports/catalogs/scripts/validate_extended_records.py`). The raw files are never
modified.

## What the raw records look like (measured)

- 75,000 records, 75,000 unique `parent_asin`s, in the manifest's order; every one is in the
  manifest, and every `rating_number` equals the manifest's.
- `price` is always a JSON number (min 0.39, max 1,799.00, 31 under $1, 13 over $1,000); no
  strings, no nulls: the selection already kept only products with one plain price.
- `average_rating` and `rating_number` are always present (so every record has both).
- `store`: missing for 441, blank for 3 (444 records have no brand).
- `categories` is empty for 2,070 records; `main_category` is missing for 1,168 (never both).
- `description` is an empty list for 39,572; for 404 it only repeats the title.
- 371 `features` hold HTML tags or entities; 4,114 feature/description texts hold non-breaking or
  zero-width spaces; 85 books carry `subtitle` and `author`.
- `details` is a dict of text, with one dict value, `Best Sellers Rank`, for 40,772 records.
- Recommended age appears under `Manufacturer recommended age` (4,246) and `Our Recommended age`
  (15), in spaced text (`3 years and up`, `6 months - 5 years`, `3 - 12 years`). `Age Range
  (Description)` (8,908) holds words (`Adult`, `Kid`, `Baby`), not an age.

## Rules (`build_extended_records`)

| Record field | Rule |
| --- | --- |
| `id` | `parent_asin`; only manifest products; a repeat keeps its first row |
| `title` | real HTML tags removed (a fixed list of tag names, so a seller's note such as `<PRICE for 1PC ONLY>` stays), entities decoded, zero-width characters removed, spaces collapsed |
| `category_path` | `categories`, with the levels that name Amazon cleaned by exact name (decision F41, `cleaning.clean_category_path`, also used for 2020): renamed `Amazon Devices & Accessories` -> `Devices & Accessories`, `Amazon Device Accessories` -> `Device Accessories`, `Amazon Devices` -> `Devices`, `Amazon Fashion Deals` -> `Fashion Deals`; dropped (the levels below move up) `SNAP EBT on Amazon`, `Amazon Student Exclusive - 20% Off Groceries`, `Top Selection from AmazonPets`; kept `AmazonBasics Accessories` (a brand line). 22 records change (8 devices, 8 SNAP EBT, 3 student-exclusive, 2 fashion deals, 1 pets), none ends up empty; when empty (2,070), a one-item path (decision F29): the most common top-level name among the categorized records of the same manifest department (a name containing "Amazon" is never chosen), or for the three departments with no categorized record at all a fixed table: `Amazon_Fashion` -> `Clothing, Shoes & Jewelry`, `All_Beauty` -> `Beauty & Personal Care`, `Health_and_Personal_Care` -> `Health & Household`. The source's own `main_category` stays in `extras` |
| `price` | the number; `low == high`; `raw` = `$5.40`-style text built from the JSON number (the source has no price text); a string holding one plain amount also parses; anything else is `None`; `listed_year` 2023 |
| `age` | `Manufacturer recommended age`, else `Our Recommended age`, through the same parser as 2020 (spaces removed first). 12 contradictory values (`36 - 10 months`, `16 - 13 years`) give `None`, text kept in `extras["age_raw"]` |
| `brand` | `store`, cleaned; blank = `None`; Amazon's grocery byline is dropped (3 records: `by` and a run of spaces in the raw value, `by             Organic Valley` becomes `Organic Valley`; brands that start with By, such as `By The Cup` and `BY BENYAR`, stay as written); the placeholder `Unknown` is `None` (3 records, any case). Media-credit strings in `store` (36 selected records start a `Format:` list) stay as written: no clear rule cleans them |
| `rating`, `rating_count` | `average_rating`, `rating_number` |
| `about` | `features` joined by ` | ` |
| `description` | `description` paragraphs joined by a space; `None` when it only repeats the title |
| `specs` | `details` as `Key: value` joined by ` | `; the rank dict as `#1,234 in Toys & Games; ...` |
| `main_image_url` | the manifest's (decision F19); blank = `None` |
| `source_url` | `None`: the raw 2023 records have none, and a built link can be dead. `extended.product_page_url(id)` builds one on request (the app's job; records never call it) |
| `extras` | `main_category`, `subtitle` (books), `age_raw` |

Text cleaning, both catalogs: entities are decoded even without a semicolon (`&amp`, `&quot`, `&nbsp`
and numeric ones such as `&#9989`), except a bare `&not` with no closing `;` (unlike `&not;` or `&notin;`), which is the English
word (`durable&not bend`, B0CCP1FWPK), not the ¬ sign.

Authors, videos, `bought_together` and extra images are left out of the record.

## Differences from 2020 worth knowing

- 2023 has a brand, ratings, a price for everyone and a category for everyone; 2020 has none of
  the first two, and a price for only 98%.
- 2023 texts are much longer (default document mean about 1,088 characters, against 520 for
  2020), because `features` are full sentences. 2023 `specs` are long, so field mixes that
  include them make the longest documents (about 22,000 characters).

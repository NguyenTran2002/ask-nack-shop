# 2020 quirks report (Catalogs seat)

Source: the pinned Parquet `data/raw/2020/0000.parquet` (sha256 verified), measured 2026-12-07
by the scripts in `reports/catalogs/scripts/` (`quirks_measure*.py`; every number here can be
reproduced with `uv run python <script>`). Row numbers are 0-based rows of the raw file. The raw
file is never modified.

**Totals.** 10,002 rows, 15 columns, 10,001 unique products (one duplicate ASIN). All 15 columns
are strings; missing values arrive as NaN.

## 0. What I verified, and what changed from the guide

| Claim in the guide / handoff | My count | Verdict |
| --- | --- | --- |
| 15 columns | 15 | confirmed |
| 10,002 rows, 10,001 unique ASINs, `B07Y45KHTS` twice (rows 4218, 9421) | same | confirmed. The two rows are the same listing (same title, price, category), with different `Uniq Id`s. |
| Price: 9,510 single, 229 ranges, 107 missing, 156 other, 4 under $1, max $5,332 | same | confirmed; breakdown of the 156 below |
| Age in 5,972 rows | 5,972 | confirmed, but the guide's "4 simple patterns" is **7 forms** and **11 values are inconsistent** (see Q4) |
| Category: 9,172 present (92%), 853 leaves, depth 2-7, `Accessories` 208, 830 uncategorized | same | confirmed |
| Boilerplate in 7,357 About fields | 7,357 | confirmed; always the first bullet |
| Spec keys lost their spaces | **7,499 rows squeezed, 739 rows spaced**, never both in one row | refined: it is two formats, not one |
| Placeholder pixel in 9,776 rows, always last (226 without) | 9,776 / 9,776 last / 226 | confirmed |
| "No image available" picture in 12 listings | 12 listings contain it; it is the *only* URL in just 5 (the other 7 are followed by the pixel). All 12 have no real photo | confirmed, wording refined |
| 25 `/images/G/` graphics, 34,057 `/images/I/` photo URLs | 25 / 34,057 | confirmed |
| 9,989 products have a main photo, 9,924 distinct main URLs | 9,989 / 9,924 | confirmed (109 products share a main photo with another) |
| `%2B` in 1,203 main URLs | **1,190** products (1,191 rows) | **1,190 is right** (the lead confirmed): the handoff's 1,203 predates decision F21 and also counted the 12 "No image available" listings, whose placeholder URL itself contains `%2B`. Measured on the main URL after dedup. |
| 27 dead main photos | not checked | needs the network: that is Adi's downloader mission |
| Main photo matches `manifests/project-2020.csv` | 0 mismatches over 10,001 ids (ids, `source_row`, photo URL) | confirmed |
| About two-thirds Toys & Games | 66.6% of all rows (72.6% of categorized) | confirmed |
| Brand blurs maker and franchise | **there is no brand column** in this conversion (the 13 empty original columns are gone) | not measurable here; `brand` stays `None` for 2020 as the contract says |

## 1. Selling Price (all 10,002 rows)

| Form | Rows | Examples | Proposed decision |
| --- | ---: | --- | --- |
| Single price `$12.97` | 9,510 | `$237.68`, `$5,332.00` (35 contain a thousands comma) | **Parse.** `low = high`. Strip `$` and `,`. |
| Range `$74.99 - $249.99` | 229 | | **Parse.** `low < high` (all 229 are strictly increasing). |
| Same price printed twice | 94 | row 39 `$6.94 $ 6 . 94`; row 282 `$10.44 $ 10 . 44` | **Parse the first number.** In 92 the second copy has identical digits; in 2 rows it is truncated (`$8.99 $ 8`), so the first is the safe one. |
| Dollars and cents separated by a space | 3 | `$ 12 63`, `$ 59 99`, `$ 14 94` | **Parse** as 12.63, 59.99, 14.94 (rule `$ D CC`). |
| Sale price + list price + scraped page CSS | 3 | row 136 `$ 19 99 $39.95 #listPriceLegalMessageText { margin-left: 4px...`; row 316 `$ 53 98 $59.95 ...` | **Parse the first number as the price** (sale, `$ 19 99` is 19.99), `low = high`. Keep the raw text verbatim in `Price.raw`. The CSS junk stays out of any document text. |
| Range ending at the placeholder `$9,999.99` | 6 (of the 229 ranges) | `$61.81 - $9,999.99` (Skywalker mini trampoline), `$32.43 - $9,999.99` (Spalding basketball), `$6.99 - $9,999.99` (hockey sticks). The six products: `B07Q42SF24`, `B000FF3E3U`, `B000GVKJDQ`, `B0064G8LLE`, `B000MREJQ2`, `B0042WSTBE`. | **Found while writing the code.** $9,999.99 is the source's own ceiling, not a price. **Parse as `low = high = the lower end`**, raw text kept. Otherwise "over $100" filters and sorts would match a $6.99 stick. 223 real ranges remain. |
| `Total price:` with no number | 42 | rows 225, 286, 290 | **No price** (`None`). |
| `from N sellers` / `from 1 seller` | 9 | `from 2 sellers` | **No price** (`None`): there is no amount. |
| `Currently unavailable.` | 3 | | **No price.** |
| Shipping text only | 2 | `& FREE Shipping. Details`; a long "FREE Shipping Get free shipping ... $25.00 ..." paragraph | **No price.** (The "$25.00" there is a shipping threshold, not a price.) |
| NaN | 107 | | **No price.** |

Total: **9,839 rows get a price, 163 do not** (9,839 + 163 = 10,002). Four prices are under $1
(`$0.99`, `$0.51`, `$0.08`, `$0.01`: rows 5980, 7393, 8598, 9365); they look real (party favors,
foil balloons, tattoos), so **keep them**. 26 prices are $1,000 or more (`$5,332.00` for a
3B Scientific ultrasonic generator, `$4,199.00` for a Gorilla Playsets treehouse): real, keep. No
currency other than `$`. `listed_year = 2020` always, `currency = USD`.
`Price.raw` always holds the source text verbatim.

## 2. Product Url and ids

- All 10,002 URLs contain `/dp/<ASIN>`; `product_id_from_url` finds an id in all of them.
- 10,001 unique. Duplicate: `B07Y45KHTS` (Tiny Tukkins Playset Assortment, `$12.97`, rows 4218
  and 9421). **Decision: keep the first row (4218)**, as the committed manifest does. (My ids,
  `source_row`s and main photos match `manifests/project-2020.csv` exactly.)
- The `ASIN:` line inside Product Specification **differs from the URL's ASIN in 107 rows**
  (row 25: spec `B07QFG72PC`, URL `B001JEPXUS`; row 323: `B07W3QNJBZ` vs `B07W5B45TG`). In only 4 of
  them is the spec ASIN among the row's `Variants`. **Decision: the URL ASIN wins** (the seat
  guide's rule), and the spec text stays verbatim.
- 72 titles repeat; 65 of those belong to different ASINs (colour/size variants). **Keep all**;
  they are different products.
- `Uniq Id` (32-hex hash) is unique but is not the product id. Keep it out of the record.

## 3. Product Name (title)

- No empty or blank titles, no leading/trailing spaces. Shortest: `Nuts`, `Firenze`, `Onirim`,
  `Pylos` (board games), and one title that is just `-`.
- 7 titles are exactly 200 characters (probably cut at the source; 128 are at least 190). Example
  ending: `...Small Pieces for Kids & Small Pieces for Adults`. **Keep as is.**
- 373 titles contain non-ASCII text (mostly `–` 344, curly quotes, `é`, `™`, `½`); 19 hold a
  non-breaking space (NBSP). One title (row 6449) holds an entity, `2&quot X 60&quot` (no semicolon; decoded to `2" X 60"`); the other 34 `&` titles are brand names such as `D&D` and `B&O`. No mojibake, no control characters. 8 titles carry a left-to-right mark (U+200E) right before a model number; the invisible-character rule removes it (also U+200F, U+2060, the invisible separator U+2063 and the soft hyphen U+00AD).
- 39 titles start with a quote character (`"Barbie Mermaid" Light Pink Bead Necklace...`).
- **Decision:** keep the text, but replace NBSP (U+00A0) with a plain space and trim. No other change.

## 4. Age ("Manufacturer recommended age" inside Product Specification)

5,972 rows have it (no other column carries it; 4,030 rows have no age). The value has lost its
spaces and comes in **7 forms**:

| Form | Rows | Example |
| --- | ---: | --- |
| `Nyearsandup` | 2,288 | `3yearsandup` |
| `N-Nyears` | 1,690 | `4-12years` |
| `Nmonths-Nyears` | 1,508 | `36months-15years` |
| `Nmonthsandup` | 282 | `18monthsandup` |
| `Nmonth-Nyears` | 129 | `5month-1years` (singular `month`, plural `years`) |
| `N-Nmonths` | 68 | `3-10months` |
| `Nmonthandup` | 7 | `1monthandup` |

All 5,972 parse with one pattern; the lower bound takes its own unit if it has one, else the unit
of the upper bound. **Decision: parse into `min_months` / `max_months`** (years x 12; "and up" =
`max_months = None`; `Age.raw` keeps the text).

**Eleven values are contradictory** (min above max after parsing): `18-8years`, `10-1years`,
`14-1years`, `5-4years`, `14-10years`, `14-8years`, `15-8years`, `36-10years`, `36-8months`,
`36-20months`, `36month-1years`. These look like a unit lost in the source (e.g. `36-8months`).
Reading the lower bound as months would fix 7 of them, but that is a guess. **Decision: for these
11, `age = None`, and keep the raw text in `extras["age_raw"]`.** Not guessing; the model can still
read the spec text. Also `20-20years` (age 20 exactly) is odd but valid: keep. Three more are impossible as written but parse, so they are **kept as written** (the model reads the spec text): `36yearsandup` (`B00YB43F6C`, `B017BZZC0O`) and `99yearsandup` (`B0017O5FCG`). (The 21-year floors are plausible, e.g. drinking-age games.)

88 of the 4,030 no-age titles mention an age ("Ages 3 months +"). **Decision: leave it in the
title for the model; do not scrape ages from free text** (mechanical cleaning only).

## 5. Category

- Present 9,172 (91.7%); **830 uncategorized** (829 of them have a price: the sparse listings
  are real products). **Decision:** `category_path = []` for the 830.
- Format: segments joined by ` | `. **Decision: split into `category_path`, top level first**,
  trimming spaces. Depth: 2 -> 1,086; 3 -> 3,932; 4 -> 1,811; 5 -> 1,982; 6 -> 335; 7 -> 26.
  No empty segments, no HTML entities.
  **Amazon-named levels (decision F41, 2026-12-09):** the 2 paths with the level `Top Selection from
  AmazonPets` (Pet Supplies) lose that level; the path keeps its other levels. No 2020 top level names
  Amazon.
- 853 distinct leaves; 23 top-level categories. Top: Toys & Games 6,662, Home & Kitchen 708,
  Clothing, Shoes & Jewelry 630, Sports & Outdoors 540, Baby Products 214.
- Vague leaves: `Accessories` 208 (parents: Scooters & Equipment 93, Dress Up & Pretend Play 51,
  Girls' costume accessories 22, ...), `Parts` 2. **55 leaves appear under more than one parent**
  (`Accessories` 11, `Costumes` 6, `Games` 5, `Masks` 5). **Decision: never use the leaf alone;
  keep the whole path** (the document builder prints the path).
- Near-duplicate top levels: `Remote & App Controlled Vehicle Parts` (22) vs `Remote & App
  Controlled Vehicles & Parts` (17). **Decision: keep as written**; they are the source's names
  and unifying them is a guess.

## 6. About Product

- Missing 273 (59 of them also have no Product Specification). Segments are joined by ` | `.
- **"Make sure this fits by entering your model number."** opens 7,357 About fields (always the
  first bullet, never the only text). **Decision: drop that exact first bullet** (a clear rule,
  no information about the product). The rest of the text stays verbatim.
- 4 fields have leading/trailing spaces (trim); 26 are under 30 characters (`0 - 48 Months`);
  13 are over 2,000 characters (max 2,614): keep.
- Characters: 1,915 contain non-ASCII (`'` 2,078 times, `"` 972, `–` 898, NBSP 486, `—` 166, `é`,
  `¾`); **35 contain a zero-width space (U+200B)**; 9 contain `★`. One field has an HTML entity
  (`8.5&rdquo;`). **Decision: remove U+200B, NBSP -> space, decode HTML
  entities; touch nothing else.** No HTML tags, no mojibake, no newlines.

## 7. Product Specification (-> `specs`)

- Present 8,370 (1,632 missing). Segments are joined by `|`; each is `Key:value`.
- **Two formats, never mixed in one row:** squeezed (`ShippingWeight:1.9pounds(Viewshippingratesandpolicies)`,
  7,499 rows have `ShippingWeight:`) and spaced (`Shipping Weight: 10.7 pounds (View shipping rates
  and policies)`, 739 rows). In the squeezed rows the **values** lost their spaces too, so they
  cannot be restored reliably.
- Most common keys (spaces ignored): `ASIN` 8,370, `ShippingWeight` 8,238, `Itemmodelnumber`
  7,719, `ProductDimensions` 7,547, `ItemWeight` 7,105, `Manufacturerrecommendedage` 5,972,
  `DomesticShipping`/`InternationalShipping` 3,764 each (a fixed sentence), `Manufacturer` 738,
  `DateFirstAvailable` 383, `Batteries` 356.
- 712 rows hold a sales-rank line (`    #474    in\xa0Longboards Skateboard`); 1,009 segments have no
  colon at all.
- Cross-checks: `Shipping Weight` column vs the spec line: 8,237 both present, **0 differ**.
  `Model Number` column vs spec: 7,705 both present, 7 differ, all only by a trailing NBSP
  (`'88101\xa0'`).
- **Decision: keep `specs` as verbatim text** (the contract says so), with NBSP -> space and
  trimmed segments. **Decided with the lead (2026-12-08):** the *document* text (not the record) never carries a
  wrong `ASIN:` line: `render_document` rewrites that line to the record's own id, so a specs
  variant cannot send a search to another product while an exact-ASIN search still works. **Confirmed by the
  lead (2026-12-09): the rewrite stays; the line is never dropped.** The
  `Domestic/InternationalShipping` lines stay for the field study to judge.

## 8. Technical Details (-> `description`)

The record has no "technical details" field; the closest is `description` (the contract allows
`description`). Present in 9,212 rows (790 missing); average 680 characters, max 14,326 (3 rows
over 5,000). It is mixed scraped page text:

- **`Go to your orders and start the return Select the ship method Ship it!`** opens 3,972 rows
  (plus a variant `Go to Your Orders to start the return Print the return shipping label Ship it!`
  in 235). It is a return-policy line, often repeated twice.
- **`show up to 2 reviews by default`**: 4,378 rows, scraped page UI.
- `Product Description` appears in 788 rows and `From the Manufacturer` in 925: the real
  description follows them.
- 1,084 contain `Color:`, 960 `Size:`; 49+ start with a shipping weight (`0.32 ounces (View
  shipping rates and policies)`). 751 repeat the last About bullet.
- After removing the return-policy line, **446 fields are empty**.
- **Decision:** `description` = Technical Details with (a) the two return-policy lines removed,
  (b) the phrase `show up to 2 reviews by default` removed, (c) NBSP/U+200B cleaned, (d) `None`
  when nothing is left. Everything else stays as written, so the model reads it as is. No model
  rewrites it.

## 9. Images (Image column)

- All 10,002 rows have an Image field; URLs are `|`-separated. 43,870 URLs in total; host
  `images-na.ssl-images-amazon.com` (43,826) or `m.media-amazon.com` (44).
- **Placeholder pixel** (`.../images/G/01/x-locale/common/transparent-pixel.jpg`, a 1x1 GIF named
  `.jpg`): 9,776 rows, always last. 226 rows have none.
- **"No image available"** (`.../I/01RmK%2BJ4pJL.jpg`): 12 listings. These 12 have no real photo,
  so `main_image_url = None`. Examples: `CGSignLab 2474284_5absw_8x3_None |"Open During Con...`,
  `"Barbie Mermaid" Light Pink Bead Necklace`, `"Llama Fun" Mini Foil Party Cone Hats`.
- 25 site graphics under `/images/G/` (size charts, `Quarterdeck`). Never a main photo.
- 34,057 product photo URLs under `/images/I/`. Photos per product: 1 -> 2,800; 2 -> 1,798; 3 ->
  1,273; 4 -> 920; 5 -> 781; 6 -> 681; **7 -> 1,733**; 10 -> 4; none -> 12 (7 is the cap).
- **Decision: `main_image_url = main_image_url(split_image_field(Image))` from the contract
  helpers**, unchanged. 9,989 products have one; 12 do not (`None`). Keep `%2B` verbatim (1,190
  main URLs; they load fine per the handoff). 109 products share a main photo with another
  product (9,989 products, 9,924 distinct URLs): not an error, no dedup.
- Not verified here: dead URLs (needs the network; Adi's downloader measures it).

## 10. Other columns

| Column | Present | What I saw | Decision |
| --- | ---: | --- | --- |
| Upc Ean Code | 34 | 11 hold two codes separated by a space (`071444764117 735533033354`) | not in the record: leave out (`extras` only if useful later) |
| Model Number | 8,230 | trailing NBSP in a few; equals the spec's model number | `extras["model_number"]`, trimmed (NBSP -> space) |
| Shipping Weight | 8,864 | same as the spec line, 0 differences | leave in the spec text; not a separate field |
| Product Dimensions | 479 | 360 of them also contain a weight (`14.7 x 11.1 x 10.2 inches  4.06 pounds`) | leave out; the spec has dimensions too |
| Variants | 2,478 | `|`-separated Amazon URLs (2 to 43 each), 2,399 include the product's own ASIN | leave out of the record (`extras["variant_ids"]` only if Adi/Nguyen need it) |
| Is Amazon Seller | 10,002 | `Y` 9,723, `N` 279 | leave out; store-irrelevant |

## 11. Other things I looked for

- Prices in other currencies: none. Empty titles: none. Fully identical rows: none (the
  duplicate ASIN rows differ in `Uniq Id`).
- Mojibake (`Ã`, `â€`): one in Technical Details, none elsewhere. Control characters: none. Newlines: none.
- Contradictions between specs: none found between `Shipping Weight` and the spec line; the
  only conflict found is the 107 ASIN mismatches and the 11 impossible age ranges above.
- Sparsity: 57 products have none of About, Specification and Technical Details; they still
  produce a valid record (title + category + price).

## 12. Decisions at a glance (what `build_project_records` will do)

| Record field | Source | Rule |
| --- | --- | --- |
| `id` | Product Url | `product_id_from_url`; keep the first row of a duplicate ASIN |
| `catalog` | | `"project-2020"` |
| `title` | Product Name | NBSP -> space, trim |
| `category_path` | Category | split on ` | `, trim; `[]` when missing |
| `price` | Selling Price | forms in section 1; `None` for 163 rows; `raw` verbatim; year 2020 |
| `age` | Product Specification | 7 forms parsed; `None` for the 11 contradictory ones (raw in `extras["age_raw"]`) |
| `brand` | | `None` (no brand column) |
| `rating`, `rating_count` | | `None` (2023 only) |
| `about` | About Product | drop the "Make sure this fits" bullet; clean characters; `None` if empty |
| `specs` | Product Specification | verbatim text, characters cleaned |
| `description` | Technical Details | return-policy lines and "show up to 2 reviews" removed; `None` if empty |
| `main_image_url` | Image | contract helpers |
| `source_url` | Product Url | verbatim |
| `extras` | | `model_number`, `age_raw` (when a contradictory age) |

## Open questions for Nguyen (nothing blocks the code)

All four were answered by the lead on 2026-12-08: (1) 1,190 is right; (2) keep Technical Details as `description`; (3) the first (sale) amount is the price, `raw` keeps both; (4) keep `high = low` for the six `$9,999.99` ranges, `raw` keeps the range.

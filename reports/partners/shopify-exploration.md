# Shopify Global Catalog exploration

Status: exploration findings are ready for lead review. The 20-query primary sample and the
successful 19-call supplemental run now cover all seven first-mission topics. Price/color
filter discrepancies and image-test limitations are findings, not passing production guarantees.
The profile and partner-record proposals are drafts. (Since then the five production entry points
have been implemented and merged in PR #6; hosting the agent profile is the lead's deploy step.)

The primary sample retains **20 distinct queries and 195 reviewed appearances** after removal
of one duplicate metrics file. The supplemental run adds two new text query strings (`armchair`
and `DEWALT DCD794D1`), giving **22 distinct text terms overall**, but those two probes did not
receive the same preview-level semantic review as the primary 20. Supplemental responses contain
146 product / 150 variant appearances, not unique products; they are kept separate from the
primary sample's denominators. There are 39 retained successful API calls across both samples.

**Key correction from detail lookup:** a search result showing one merchant expanded to five
merchants in `get_product`. Search previews alone cannot establish lack of cross-seller grouping.
Section 9 gives all live capability outcomes; the earlier sections retain the original sample context.

## Method and evidence

Kevin ran `shopify_first_query.py` in his ordinary Mac terminal. The script sends one JSON-RPC
`tools/call` request to `search_catalog`, with Shopify's documented example agent profile for
exploration only. It uses no API key or LLM and adds no buyer IP, address or location fields.

The script saves measurements and field-presence counts under git-ignored `data/partners/`.
Product previews are displayed in the terminal, not persisted by the script. The observations
about product identity and merchants below come from the previews Kevin supplied for these runs;
they cannot be reconstructed from the metrics file alone.
The seven-query batch was supplied in `Pasted text(2).txt` (49,485 bytes, 1,656 extracted lines),
read in full for this review. Its seven query sections each contain ten product previews.
The next ten queries were supplied in `Pasted markdown(8).md` (78,097 bytes, 4,725 extracted
lines), also read in full. Markdown whitespace and quoting escapes were normalized only for
parsing the transcript; the uploaded source was not edited. All ten sections contain ten previews.
All observations below are assistant reviews of source claims, not an executed comparables
judge, independent merchant verification or a labelled accuracy benchmark.

## 1. First live query

Evidence file: `data/partners/shopify-query-20261208T232835384720Z-metrics.json`.

| Measurement | Observed value |
| --- | --- |
| Request time | December 8, 2026, 17:28:35 America/Chicago (23:28:35 UTC) |
| Query | `KitchenAid stand mixer` |
| Requested result limit | 5 |
| HTTP status | 200 |
| Client-observed elapsed time | 0.322870 seconds |
| Decoded HTTP response body size (`len(response.content)`) | 58,668 bytes |
| Returned product groups | 5 |
| Returned variants | 5, one per product group |
| Distinct merchants in the supplied preview | 4 |
| More results available | `has_next_page = true` |
| Catalog message codes | None |

This establishes a successful request and usable response for this query from Kevin's terminal.
It is one timing observation, not an estimate of typical latency, tail latency or reliability.
A next-page flag is not evidence that fetching the next page works.

## 2. Fields observed in the sample

The catalog envelope contained `ucp`, `products`, `pagination` and `messages`.
Counts below measure key presence, not non-null values, correctness or guaranteed availability.

| Level | Keys present in all 5 records in this sample |
| --- | --- |
| Product | `id`, `title`, `description`, `handle`, `media`, `metadata`, `variants`, `price_range` |
| Variant | `id`, `title`, `description`, `handle`, `url`, `seller_product_id`, `price`, `availability`, `media`, `seller`, `checkout_url`, `condition`, `eligible`, `source` |

| Level | Field | Presence | Sample coverage |
| --- | --- | --- | --- |
| Product | `rating` | 4/5 | 80% |
| Product | `options` | 1/5 | 20% |
| Variant | `list_price` | 4/5 | 80% |
| Variant | `rating` | 4/5 | 80% |
| Variant | `fulfillment` | 3/5 | 60% |
| Variant | `options` | 1/5 | 20% |

Implementation implication: ratings, option details, fulfillment and list prices need explicit
missing-value handling. Fields observed in every result must still be checked against the API
schema and a larger sample before treating them as required. Aggregate and nested coverage now
appear in Sections 8–9 and the linked field appendix.

The official reference marks product `description`, `options`, `metadata.top_features`,
`metadata.unique_selling_points` and variant `condition` as Inferred. A returned `new` label
therefore does not establish independently verified merchant condition.

## 3. Product identity and grouping

The five titles describe mixer units, with no obvious accessory-only listing in the supplied
preview. This is a title-level observation, not an independent verification of each offer.

The results span Classic 4.5-quart, 7-quart bowl-lift, Ultra Power Plus 4.5-quart and Artisan
products. The white Classic `K45SSWH` and black Classic `K45SSOB` appeared as separate product
groups, both from the same merchant. Different colors/models must not automatically be treated
as interchangeable for a shopper seeking an exact version.

All five product groups contained only one returned variant. This sample therefore does not
test whether Shopify correctly combines the same item from multiple sellers. It also does not
show that other sellers do not exist elsewhere in the catalog. Four distinct merchants across
five different product groups is not evidence of same-product comparison shopping.

These five prices must not be pooled into an exact-product price statistic: the candidate set
contains different product identities. The comparables judge must select an appropriate group
first, and the price-statistics function must refuse if fewer than three eligible listings remain.

The targeted follow-up below checks an explicit model number. Treat zero or few matches as a
coverage finding, not proof that the integration failed.

## 4. Exact-model follow-up

Evidence file: `data/partners/shopify-query-20261208T233726573785Z-metrics.json`.
Identity observations use Kevin's supplied terminal preview; the metrics file alone contains
no titles, conditions, seller IDs or prices.

| Measurement | Observed value |
| --- | --- |
| Request time | December 8, 2026, 17:37:26 America/Chicago (23:37:26 UTC) |
| Query | `KitchenAid K45SSWH` |
| Requested result limit | 10 |
| HTTP status | 200 |
| Client-observed elapsed time | 0.445750 seconds |
| Decoded response body size | 67,187 bytes |
| Returned product groups / variants | 10 / 10 |
| Variants / distinct sellers within each group | 1 / 1, for all 10 groups |
| Distinct sellers across the page | 8 |
| Variants missing a seller ID | 0 |
| More results available / catalog message codes | `true` / none |

For a shopper seeking a complete white K45SSWH mixer, the following is a preliminary
assistant review of titles and returned condition fields, not an executed comparables-judge
evaluation or independently verified ground truth. Ranks are one-based positions in this page.

| Ranks | Count | Observation | Implication |
| --- | --- | --- | --- |
| 1, 2, 6 | 3 | Explicit K45SSWH white mixer titles; condition `new` | Candidates for `same_new`, pending detailed identity and condition checks |
| 3 | 1 | Explicit K45SSWH white mixer title; condition `secondhand` | Candidate for `same_used`; keep separate from new offers |
| 4 | 1 | Black K45SSOB mixer | Different requested version; not an exact white-model match |
| 5, 8, 9, 10 | 4 | Agitator shaft, two beater listings and a power cord | Accessories or replacement parts, not complete mixers |
| 7 | 1 | White 4.5-quart Classic mixer, but no exact model number in the preview title | Insufficient preview evidence; inspect details before assigning an exact-match label |

Four of this page's ten results are visibly accessories: 40% for this single query/page, not an
overall catalog error rate. Even an explicit model-number query retrieves compatible parts and
other versions. Keyword inclusion alone cannot decide product equivalence.

The four explicit white K45SSWH titles came from four sellers in four different product groups,
including the three marked `new`. This is evidence of apparent same-model fragmentation in this
sample. Full descriptions, identifiers and bundle contents have not been inspected, so it does
not prove those offers are identical or that every separate group is a grouping defect. The
client must preserve source product and offer IDs; the judge must compare candidates across
groups rather than assuming a shared group is necessary for a match. No group in either run
demonstrated multiple sellers in those search views. The later detail probe in Section 9
revealed a five-seller group and changes the overall grouping interpretation.

Condition remains Shopify-inferred. Do not promote `new` or `secondhand` into independently
verified condition. Do not pool all ten prices; three title-level new candidates alone do not
establish a validated price-statistics result. A large price difference also cannot establish
which merchant is reliable or whether a listing is fraudulent.

Field coverage changed in this follow-up:

| Level | Field | Presence in the 10-result sample |
| --- | --- | --- |
| Product | `metadata` | 9/10 |
| Product | `rating` | 7/10 |
| Product | `options` | 1/10 |
| Variant | `list_price` | 4/10 |
| Variant | `rating` | 3/10 |
| Variant | `fulfillment` | 9/10 |
| Variant | `options` | 1/10 |

Other top-level keys present in all five records of the first sample remain present in all ten
here. In particular, `metadata` was present in 5/5 first-run products but is missing from one
follow-up product. This demonstrates why small-sample field presence must not be treated as an
API requirement. The later supplemental run adds nested-field inspection and an actual pagination test.
Their latencies are individual observations with different queries and limits, not a controlled
performance comparison.

The AirPods Pro probe below extends coverage beyond kitchen appliances.

## 5. AirPods Pro: generations, currencies and possible duplicate listings

Evidence file: `data/partners/shopify-query-20261208T234611763086Z-metrics.json`.
The measurements were checked against the saved file; title, currency and condition observations
come from Kevin's supplied terminal preview. No model judge or merchant-detail verification ran.

| Measurement | Observed value |
| --- | --- |
| Request time | December 8, 2026, 17:46:11 America/Chicago (23:46:11 UTC) |
| Query / requested limit | `AirPods Pro` / 10 |
| HTTP status / elapsed time | 200 / 0.310502 seconds |
| Decoded response body size | 85,028 bytes |
| Returned product groups / variants | 10 / 10 |
| Variants / distinct sellers within each group | 1 / 1, for all 10 groups |
| Distinct sellers / variants missing seller ID | 7 / 0 |
| More results available / catalog message codes | `true` / none |
| Offer currencies in the supplied preview | USD: 8; UYU: 1; INR: 1 |
| Inferred conditions in the supplied preview | `new`: 8; `secondhand`: 2 |

Ranks below refer to positions in this page. These are descriptions of listing claims, not
verified Apple product identities, authenticity, condition or warranty coverage.

| Ranks | Count | Preview observation |
| --- | --- | --- |
| 1, 4, 5, 6 | 4 | Titles specify second generation and USB-C; condition `new` |
| 8, 9 | 2 | Titles specify second generation; condition `secondhand`; rank 9's URL mentions USB-C but its title does not |
| 2, 3 | 2 | Titles specify Pro 3; condition `new` |
| 7, 10 | 2 | Preview titles do not establish a specific generation/model |

The broad query does not itself choose a target generation. Several generations may be relevant
to discovery, but a same-product statistic must first fix the target generation/version, then
separate conditions and resolve unclear records. These titles do not clearly identify any
accessory-only listing; that is a preview-level observation, not a claim that this query never
returns accessories. Included charging cases/cables alone do not establish a special bundle.

**Mixed currencies.** The request supplies no location or currency context, and this page
contains three currencies. Raw integer amounts must retain their currency and unit convention;
they cannot be ranked or pooled as if all were USD. Normalize minor units using the currency's
appropriate exponent, not an unconditional division by 100 for every possible currency. Do not
silently convert exchange rates or infer a buyer location. Currency conversion was not tested.

**Possible same-seller duplication.** Ranks 1 and 5 have identical preview titles, seller IDs,
amounts/currencies and inferred conditions, but different product IDs and variant URLs. These
are two returned listings from one merchant, not two independent merchants. They might be
duplicate listings or differ in details not shown here. Do not merge by title alone, and do not
claim four second-generation new listings represent four sellers: those four rows cover three
sellers. Preserve identity evidence for later review; independent-seller counts are separate
from the existing contract's listing count.

**Cross-seller grouping and provenance.** All ten groups again have a single variant/seller.
Possible same-version offers remain split across groups. Low prices, merchant names and words
such as warranty or certified do not verify authenticity or merchant reliability. Keep merchant
claims and Shopify-inferred fields attributed as such.

Field-presence counts: product `rating` 9/10, `metadata` 9/10, `options` 7/10; variant `rating`
8/10, `list_price` 9/10, `fulfillment` 9/10 and `options` 7/10. Other previously observed common
top-level product/variant keys were present in all ten. Nested-field observations are now included in the field appendix.

### Note for the lead: currency and offer identity

Read-only contract inspection confirms that `PartnerOffer` carries `currency`, but `Listing`
and `PriceStats` do not. Passing mixed-currency partner amounts into the shared statistics
function would lose the information needed to detect the mismatch. Proposed implementation
boundary: preserve currencies on partner offers and explicitly restrict any statistics input
to a single known currency before constructing `Listing` objects. A currency-bearing result
or an explicitly agreed USD-only statistics policy needs a shared-contract/product decision;
this report does not change those contracts or implement that policy. Other-currency offers
may still be displayed with their original currency.

`PartnerOffer` also has no explicit merchant-ID or offer-ID fields. Its `merchant` string and
URL do not express the full original identifiers. Include a provenance/identity mapping proposal
in the first mission's partner-record design so possible duplicates can be inspected without
merging unrelated offers. No shared files were edited. This note went to the lead with PR #3;
the answers are in `handoffs/2026-12-08-kevin-pr3.md`, and decision F37 later replaced its
USD-only currency answer with marked approximate conversions.

The next batch below completes requests for the remaining required example terms and adds toys,
footwear and tools. Its previews have now been reviewed from Kevin's uploaded transcript.

## 6. Seven-query batch: measurements and preview review

Kevin ran the existing script in his terminal. The following measurements were read directly
from the seven saved metrics files, with product previews subsequently read from his uploaded
transcript. Every request used a limit of 10 and returned HTTP 200 with 10 product groups.
Request times span December 8, 2026, 17:53:41 to 17:53:49 America/Chicago.

| Query | Elapsed seconds | Distinct sellers | Evidence file under `data/partners/` |
| --- | --- | --- | --- |
| Echo Dot | 0.329497 | 10 | `shopify-query-20261208T235341311710Z-metrics.json` |
| Google Nest Mini | 0.272444 | 10 | `shopify-query-20261208T235342817239Z-metrics.json` |
| Fitbit Charge | 0.312027 | 9 | `shopify-query-20261208T235344250401Z-metrics.json` |
| Samsung Galaxy | 0.292282 | 10 | `shopify-query-20261208T235345724062Z-metrics.json` |
| LEGO Classic | 0.257177 | 6 | `shopify-query-20261208T235347174198Z-metrics.json` |
| Nike Air Max | 0.246098 | 8 | `shopify-query-20261208T235348586111Z-metrics.json` |
| DEWALT cordless drill | 0.276204 | 5 | `shopify-query-20261208T235349985562Z-metrics.json` |

This brought measured coverage to ten distinct queries, including all six example terms required
by the seat guide. Section 7's ten further queries then completed the 20-query primary sample
(22 distinct text strings with the supplemental probes; Section 13). The preview findings below
use the uploaded transcript, not seller counts alone.

### Observed currencies and inferred conditions

Counts refer to the ten returned variant previews per query. `new` and `secondhand` remain
Shopify-inferred, not verified condition. Currency counts were calculated from the preview JSON.

| Query | Currency counts | `new` | `secondhand` |
| --- | --- | --- | --- |
| Echo Dot | USD 8, GEL 1, DOP 1 | 10 | 0 |
| Google Nest Mini | USD 7, BND 1, THB 1, KES 1 | 10 | 0 |
| Fitbit Charge | USD 9, KES 1 | 8 | 2 |
| Samsung Galaxy | USD 9, GBP 1 | 7 | 3 |
| LEGO Classic | USD 9, TZS 1 | 8 | 2 |
| Nike Air Max | USD 9, EUR 1 | 10 | 0 |
| DEWALT cordless drill | USD 10 | 10 | 0 |

Across these 70 previews there are 61 USD and nine non-USD amounts, with 63 `new` and seven
`secondhand` labels. Six of seven queries contain mixed currencies. This reinforces the need to
preserve currency before normalizing amounts or computing statistics; no exchange-rate
conversion has been performed.

### Identity findings by query

Positions below are one-based within each query's returned page. Titles and URL slugs are source
claims; a slug can be stale and must not automatically override a title or verified identifier.

| Query | Observations from the previews | Consequence for comparison |
| --- | --- | --- |
| Echo Dot | Multiple titles explicitly specify fifth generation; others only say newest model or Smart Speaker. Colors include white, blue and charcoal. Rank 8 says fifth generation in its title but its URL slug says fourth generation. | Check generation and color against the shopper's intent; resolve conflicting identity evidence before an exact-match judgment. |
| Google Nest Mini | Most titles specify second generation, with charcoal, chalk and unspecified/multiple colors. Rank 6 says charcoal in its title but white in its URL slug. Rank 7 includes a regional model suffix. | A shared product-family name does not establish the same selected color or regional version. Missing or conflicting variant details remain unresolved. |
| Fitbit Charge | Ranks 5, 6 and 9 are chargers/cables; ranks 1, 2, 7, 8 and 10 name Charge 6, rank 3 names Charge 4 and rank 4 names renewed Charge 2. Rank 7 says refurbished. | Exclude three accessory listings from whole-tracker statistics; separate generations and conditions. `secondhand` alone does not distinguish used from refurbished. |
| Samsung Galaxy | Titles span S24, S25 Ultra, S10, Z Flip 5, A37, S21 Plus, A16, S23 Ultra and S21. They also differ in storage, regional model, SIM and unlocked descriptions. | Treat Galaxy as a broad family query; fix the target model, configuration and condition before calculating a comparable price. These names are listing claims, not independently verified release/specification facts. |
| LEGO Classic | Nine titles provide different set numbers; rank 2 only names the family and is marked secondhand. Its URL suggests loose/by-weight bricks, which needs detail confirmation. | Use set number and contents, not the Classic family name; do not assume a used listing contains a complete set. |
| Nike Air Max | Titles span 90, Plus, 270, 2017, 95 and LTD 3, with different colors/style codes. The three Air Max 90 records have different style codes in the visible URL/title. Selected shoe sizes are not shown in this preview format. | Match model, style/color and actual selected size. Missing preview sizes cannot be interpreted as missing API size options. |
| DEWALT cordless drill | Ranks 1, 2 and 10 name the DCD794D1 kit; rank 6 is DCD794B tool-only. Other rows include different drill/hammerdrill models, 12V/20V titles and both kits and bare tools. | Keep kits and bare tools distinct; inspect model suffixes and included batteries/charger instead of pooling all drill-family results. |

The Fitbit accessory rate is 3/10 for this page, not a global error rate. No other row in this
batch is clearly accessory-only from its title; that does not independently verify the contents
of those offers. Broad queries legitimately return several family members, so relevance and
exact-product comparability are separate questions.

### A concrete grouping check: DCD794D1

DEWALT ranks 1, 2 and 10 explicitly name the same kit model, have three distinct seller IDs,
three distinct product IDs, USD amounts and inferred `new` condition. Each appears in its own
single-variant group. This is a useful apparent fragmentation example, although detailed kit
contents and identifiers still need validation. It supplies three candidate listings, not an
automatically validated three-comparable statistic. Rank 6's bare-tool model must not be mixed
into the kit group. Future exact-model queries can test whether query specificity changes this
pattern; this batch does not answer that question.

All 70 batch groups contain one returned variant/seller, consistent with the saved measurements.
Across those ten search pages, no returned group demonstrated multiple sellers. This describes
the observed response view; it does not establish that the catalog lacks grouping internally or
that a detail lookup could not reveal additional offers. At that point only search previews had been reviewed. Section 9 adds nested fields, another
page and `get_product`, including an observed multi-seller group. Exact package equivalence
remains unverified; the report does not claim independent merchant ground truth.

## 7. Ten additional departments and query configurations

Evidence: `Pasted markdown(8).md` and ten saved metrics files from
`shopify-query-20261209T001203645340Z-metrics.json` through
`shopify-query-20261209T001216238349Z-metrics.json`. These calls ran on December 8, 2026,
18:12:03–18:12:16 America/Chicago. All returned HTTP 200, ten groups, ten variants, a next-page
flag and no message codes. Every group again had one returned variant/seller.

| Query | Elapsed seconds | Distinct sellers | Currency counts | Inferred new / secondhand |
| --- | --- | --- | --- | --- |
| Instant Pot Duo 6 quart | 0.249559 | 8 | USD 10 | 10 / 0 |
| Logitech MX Master 3S | 0.245538 | 10 | USD 7, KES 1, AUD 1, JOD 1 | 9 / 1 |
| Canon EOS R50 camera kit | 0.254992 | 10 | USD 10 | 10 / 0 |
| Fender Player Stratocaster | 0.241877 | 1 | USD 10 | 10 / 0 |
| Wilson Evolution basketball | 0.214548 | 10 | USD 10 | 10 / 0 |
| CeraVe Moisturizing Cream 16 oz | 0.249678 | 10 | USD 6, KES 1, BDT 1, GBP 1, AUD 1 | 10 / 0 |
| Purina Pro Plan adult dog food | 0.227860 | 10 | USD 10 | 10 / 0 |
| Graco Extend2Fit car seat | 0.248466 | 5 | USD 9, CAD 1 | 8 / 2 |
| Fiskars bypass pruning shears | 0.237558 | 10 | USD 9, AUD 1 | 10 / 0 |
| Samsonite Freeform carry on spinner | 0.253556 | 9 | USD 10 | 9 / 1 |

This batch contains 91 USD amounts and nine amounts in other currencies. Four of ten queries
mix currencies. Conditions are inferred `new` for 96 rows and `secondhand` for four; this is
not merchant verification. Same-currency amounts still require matching product identity,
quantity, selected options and condition before computing statistics.

### Preview findings

Ranks are one-based within each query. These findings inspect titles and the displayed fields;
they do not assume unshown variant options or independently validate product claims.

| Query | Concrete observation | Implication |
| --- | --- | --- |
| Instant Pot Duo 6 quart | Ranks 2/3 name Duo Plus and rank 5 names Duo Crisp + Air Fryer; other titles name Duo. | A shared capacity and brand do not make different series the same appliance. |
| Logitech MX Master 3S | Rank 1 names Business; ranks 4/5 name Mac; rank 7 says Like New and is marked secondhand. | Match edition, color, included receiver and condition; do not infer missing package contents. |
| Canon EOS R50 camera kit | One-lens, two-lens, creator/accessory bundles and a white-camera bundle appear together; rank 9 only says three variants. | Fix camera color and exact lens/accessory contents; rank 9 does not identify the selected package in the preview. |
| Fender Player Stratocaster | All ten seller IDs belong to one merchant. Titles include Player II, Modified, HSS, left-handed, Standard, Classic Vibe and Affinity. | Ten results are not ten sellers; series, pickup configuration and handedness distinguish candidates. |
| Wilson Evolution basketball | Rank 3 is personalized; rank 4 offers three sizes; several titles specify size 7/29.5 inches; rank 10 names USA Edition. | Confirm selected size/edition and customization; do not treat unspecified sizes as equal. |
| CeraVe Moisturizing Cream 16 oz | Ranks 9/10 explicitly contain two 16-oz containers. Other titles distinguish jar/pump or omit size, while some use 453/454 g. | Separate single containers from multipacks and inspect size/packaging; do not interpret a two-container price as a one-container price. |
| Purina Pro Plan adult dog food | Titles mix salmon, beef and chicken recipes, sensitive-skin/stomach, large-breed and shredded formulas. Only rank 10 explicitly states a 5-lb quantity in its title. | Match formula and bag weight; the preview cannot establish most selected bag sizes. |
| Graco Extend2Fit car seat | Titles include 2-in-1, 3-in-1 and unspecified configurations, several color names, and two inferred secondhand offers. | Match configuration, color and condition rather than the family name alone. |
| Fiskars bypass pruning shears | Several titles name 5/8-inch cutting capacity, rank 5 names 3/4-inch capacity, and rank 10 names an 8-inch pruner length. Ranks 2/6/7 share the same title but have distinct sellers. | Distinguish length from cutting capacity and confirm model/SKU; identical descriptive titles alone do not prove identical products. |
| Samsonite Freeform carry on spinner | Ranks 1/2 name medium/large; rank 10 is 24 inches; rank 6 is a 21/28-inch set; other rows name carry-on or 21 inches, with one secondhand offer. | Separate carry-on, larger bags and multi-bag sets. Airline-specific cabin eligibility was not evaluated. |

No title in these ten pages clearly describes only a compatible accessory for the queried
whole product. Bundled accessories, variant differences and multipacks are still material:
a relevant result is not necessarily an exact comparable. This is a limited title-level review,
not a measured catalog-wide accessory rate.

### Deduplication and timing summary

On Kevin's request, the repeated DEWALT metrics file
`shopify-query-20261209T001135738437Z-metrics.json` was deleted. The original
`shopify-query-20261208T235349985562Z-metrics.json` was retained. The cleanup checked
that both files identified the same query; it did not delete another query's results.
The repeated historical API request still happened, but its saved record no longer appears
in the dataset or counts. There are now 20 metrics files and 20 distinct query strings.

For those retained runs, elapsed time ranges from 0.214548 to 0.445750 seconds; the median is
0.254274 seconds and the mean is 0.274424 seconds. The initial query requested five results,
the others ten; queries also differ. These are observations from Kevin's integration session,
not controlled latency benchmarks or reliability estimates. Failed attempts were not saved
by the original script; successful files alone cannot establish a failure rate.

Across the 20 reviewed query pages, there are 175 USD and 20 non-USD appearances; 11 pages mix
currencies. The inferred conditions are 181 new and 14 secondhand. Repeated product appearances
across queries have not been deduplicated. No returned group in this response view has shown
multiple sellers. The later detail probe does show multiple sellers, and pagination was exercised
with two overlapping IDs; see Section 9.

## 8. Field coverage across all 195 appearances

Recomputed from the 20 retained metrics files, rather than extrapolated from the first page.
These are key-presence counts; the original measurements do not distinguish absent from null
values inside nested objects. No observed count establishes a schema guarantee.

| Level | Fields | Present / 195 |
| --- | --- | --- |
| Product | `id`, `title`, `description`, `handle`, `variants`, `price_range` | 195 each |
| Product | `media` | 193 |
| Product | `metadata` | 175 |
| Product | `rating` | 92 |
| Product | `options` | 89 |
| Variant | `id`, `title`, `description`, `handle`, `url`, `seller_product_id`, `price`, `availability`, `seller`, `checkout_url`, `condition`, `eligible`, `source` | 195 each |
| Variant | `media` | 193 |
| Variant | `fulfillment` | 146 |
| Variant | `list_price` | 92 |
| Variant | `options` | 88 |
| Variant | `rating` | 86 |

This accounts for every top-level product/variant key observed by the original script.
The supplemental script records every nested response path, Python value types, null counts,
occurrences and immediate-parent counts for each successful response. For dictionary keys the
parent count is the presence denominator; array-item counts can exceed the number of parent
arrays. It retains field names and counts, not field values. The completed run observed 172
normalized nested paths across 18 catalog responses. The complete reviewable table, with types,
parent denominators and null counts, is [shopify-field-schema.md](shopify-field-schema.md).

For example, `exact_model` returned 139 paths: descriptions are objects with `plain` text;
prices contain integer `amount` and string `currency`; ratings have `value`, `count` and scale
bounds; sellers include ID/name/domain/URL and policy links; media include type/URL, dimensions,
alt text and preview metadata. The detail/other probes additionally exposed option availability,
media source files, low-stock flags, selected options and selling-plan/shipping requirements.
These observations inform a parser; they do not make every observed field mandatory.

## 9. Supplemental live checks and how to run them

From the repository root:

```sh
uv run python reports/partners/shopify_capability_probe.py
```

The script performs at most 24 catalog calls (19 in the complete offline scenario), spaced
one second apart, plus at most three product-photo downloads. It makes no LLM calls, uses
no API key, and sends no buyer IP/address/location fields. It does not fetch the original
20-query batch again. Targeted repeated terms serve specific functional checks, not additional
unique-query coverage. There is no automatic retry or unlimited pagination.

| Check | Procedure | Saved evidence / interpretation |
| --- | --- | --- |
| Discovery | `tools/list` with the exploration profile | Tool names or the actual error |
| Group detail | K45SSWH search; `get_product` for the first three identified groups; `lookup_catalog` for those IDs | Search/detail variant and seller counts, ID resolution and every observed field path; additional offers may appear in detail |
| Pagination | Nike Air Max page 1 then one returned cursor | Cursor forwarded unchanged, page ID counts, overlap and new IDs; no next-page flag alone is treated as proof |
| Price | KitchenAid, USD context, 5,000–40,000 minor units | Checks returned USD offer amounts only; another currency is unknown, not silently converted |
| Rating | KitchenAid, variant score >=4 with >=1 review | At least one qualifying **variant** per group; product-level ratings cannot substitute |
| Color | Nike Air Max, Color=Black | Exact structured option labels; titles and compound color names cannot independently verify the filter |
| 3D | Armchair, media type `model_3d` | Actual product media type, not a title containing “3D”; zero results recorded as empty |
| Photos | One available Shopify-CDN photo from each of mixer, shoe and drill results | Three image-only and three image-plus-text searches; source product's rank and top-10 recovery |

Photo testing uses catalog product photos, not private shopper photos. Same-photo recovery is
an intentionally narrow integration measure; it cannot establish performance on cluttered,
cropped or unfamiliar shopper photos. The script does not claim human visual quality was assessed.
Descriptions/package contents and unclear color/identity cases still need review before asserting
that offers are truly interchangeable. All merchant claims remain unverified.

For filters, `consistent` means the returned evidence matches the requested rule; it does not
prove filtering changed the ranking or establish recall. `empty`, `unknown`, `not_matched`,
message codes and response errors remain visible. Any catalog message triggers review; a returned
message may explain a currency conversion or ignored filter. Missing evidence never passes.

### Automatic outputs

Each invocation creates `data/partners/capability-<UTC timestamp>/`:

- `summary.md`: readable call outcomes and all check results.
- `results.json`: the same outcomes plus complete nested field profiles and per-call counts.

Files are written after each request and again when the run ends, including on transport failure.
The original `shopify_first_query.py` still saves metrics only; its historical previews cannot be
recovered from those metrics. The new script saves analytical results automatically. It intentionally
does not create persistent raw response/photo fixtures or a price database.

### Earlier blocked attempt in the agent environment

December 8, 2026, 18:33:05 America/Chicago:
`data/partners/capability-20261209T003305172149Z/summary.md` records one attempted `tools/list`,
ending in `ConnectError: [Errno 8] nodename nor servname provided, or not known` after 0.002267 s.
No HTTP response or product result was received. The run stopped; it contributes **zero** successful
capability checks and is separate from the 20 retained successful text queries. This is an agent-shell
network limitation, not evidence that Kevin's Mac terminal or the Shopify API is broken.


### Successful live run and review

Kevin ran the harness in his ordinary Terminal on December 8, 2026 at 18:39:13 America/Chicago.
Evidence: `data/partners/capability-20261209T003913374229Z/{summary.md,results.json}`. Both files
were read directly. The raw `run_finished_review_required` status is intentionally preserved:
it means the harness finished and left interpretation to this report, not that the run failed.
All 19 calls returned HTTP 200 and passed JSON-RPC/MCP/UCP response checks. This is one
successful session, not a service reliability estimate. No LLM or checkout call was made.

| Call | Seconds | Products | Variants |
| --- | --- | --- | --- |
| `discover_tools` | 0.163152 | — | — |
| `exact_model` | 0.194967 | 10 | 10 |
| `detail_1` | 0.149345 | 1 | 5 |
| `detail_2` | 0.137521 | 1 | 1 |
| `detail_3` | 0.123461 | 1 | 1 |
| `lookup_three` | 0.149969 | 3 | 3 |
| `pagination_page_1` | 0.246723 | 10 | 10 |
| `pagination_page_2` | 0.221733 | 10 | 10 |
| `filter_price` | 0.183183 | 10 | 10 |
| `filter_rating` | 0.181998 | 10 | 10 |
| `filter_color` | 0.201835 | 10 | 10 |
| `filter_model_3d` | 0.193660 | 10 | 10 |
| `kit_model` | 0.199278 | 10 | 10 |
| `mixer_image_only` | 0.529172 | 10 | 10 |
| `mixer_image_and_text` | 0.701353 | 10 | 10 |
| `shoes_image_only` | 0.383996 | 10 | 10 |
| `shoes_image_and_text` | 0.558242 | 10 | 10 |
| `drill_image_only` | 0.388092 | 10 | 10 |
| `drill_image_and_text` | 0.742893 | 10 | 10 |

Overall elapsed range: 0.123461–0.742893 s, median 0.199278 s. The eight text-search calls had
median 0.197123 s; six image-search calls had median 0.543707 s. Queries/payloads differ, so this
is descriptive session evidence, not a controlled speed comparison. Photo-download time and
one-second pacing intervals are excluded from these per-call timings.

#### Grouping and lookup findings

| Search result selected for detail | Search offers / sellers | Detail offers / sellers | Detail currencies | Returned requested ID? |
| --- | --- | --- | --- | --- |
| First K45SSWH result | 1 / 1 | 5 / 5 | USD 4, GBP 1 | Yes |
| Second K45SSWH result | 1 / 1 | 1 / 1 | USD 1 | Yes |
| Third K45SSWH result | 1 / 1 | 1 / 1 | USD 1 | Yes |

All five first-detail offers were inferred `new`; the second detail was inferred `new`, the
third `secondhand`. `lookup_catalog` resolved all three requested IDs. The five-seller result
is direct evidence of grouping hidden by the search response view. It corrects any inference
that one returned search variant means one merchant exists for that product. The earlier
same-model fragmentation observations remain candidates for review; they do not prove that
Shopify has no internal grouping or that every split group is erroneous.

Implementation: discover candidates through search, then fetch relevant product details within
the call budget before comparing merchants. Detail offers still need exact model/selected option,
bundle, condition and currency checks. The first detail itself mixes USD and GBP; all five
amounts must not enter one price statistic. No independent package/authenticity verification
was performed, and the saved counts cannot reconstruct the full descriptions or kit contents.

#### Pagination and filters

| Capability | Measured result | Conclusion |
| --- | --- | --- |
| Pagination | Page 1: 10 IDs; page 2: 10 IDs; overlap: 2; new: 8 | Cursor fetching works in this case, but pages are not disjoint. The union is 18 IDs. Deduplicate by source ID while preserving separate offers. |
| USD price 5,000–40,000 minor units | 8/10 groups had a returned USD offer in range; 2/10 did not; all ten displayed offer currencies were USD; `price_filter_applied` returned | Unresolved discrepancy, not a blanket pass. Revalidate visible prices before presenting a hard budget match. |
| Variant rating >=4, count >=1 | 10/10 groups had a qualifying returned variant rating | Consistent on this sample; missing ratings must still stay unknown. |
| Color=Black | Exact structured label evidence in 3/10; available labels did not match in 2/10; insufficient color-label evidence in 5/10 | Exact-label consistency is limited; not a measured 30% semantic accuracy rate. Verify the selected option before promising a color. |
| `model_3d` | 10/10 groups included actual product media of that type | Consistent on this sample; no claim about rendering or model quality. |

The price message's saved field profile contains `applied_usd.min/max`, `conversion.min/max`
and `request_currency`, but the script did not retain their values or message text. The two
out-of-range returned offers are real checker outcomes; this evidence cannot establish whether
server-side conversion, product-level eligibility, response-offer selection or another cause
explains them. Do not label the API defective or report the filter fully verified. A targeted
follow-up would need applied bounds and individual predicates while the response is live.

For color, `options` existed on all ten products and nine variants; that is not the same as
having a usable Color option. Size options alone do not establish color, and labels such as a
compound colorway are not an exact `Black` match. The saved counts do not establish which
of these explanations applies to each record. Notably, the color response contained nine USD
and one CAD offer despite USD request context: context must not be treated as a currency filter.

#### Three product photos, six requests

| Source photo | Bytes | Image-only source-product rank | Image + text rank |
| --- | --- | --- | --- |
| Mixer | 221,928 | 2 | 3 |
| Shoes | 107,132 | 1 | 1 |
| Drill | 130,280 | Not in top 10 | 1 |

All were JPEGs from the returned public Shopify CDN media, and every image call returned ten
results. Source-product recovery within ten results was **2/3 for image-only** and **3/3 for
image + text**; first-position recovery was 1/3 and 2/3, respectively. Added text recovered the
drill source, preserved the shoe's first rank, and moved the mixer from rank 2 to rank 3. This
supports offering text context with photos; it does not establish that text always improves rank.

These are same-photo, same-product-ID recovery observations on three known catalog images.
A visually similar or equivalent item under another ID would count as a miss here; a matching
ID does not verify merchant claims. Human visual relevance, accessory confusion, alternate
viewpoints, clutter and private shopper photos were not assessed. No general image-accuracy
percentage or production acceptance claim is warranted from this small integration sample.

### Resulting implementation decisions

1. Use search for discovery and bounded detail lookup for merchant comparison; do not infer
   seller coverage from the one-variant search representation.
2. Preserve currency and inferred-field provenance. Recheck returned offers against hard user
   constraints, and explain uncertainty when selected options cannot be established.
3. Deduplicate paginated product IDs and exact source-offer IDs; title resemblance is not identity.
4. Prefer image-plus-text when the shopper provides both, while retaining the original intent.
5. Treat price/color checks as open integration issues in implementation, not reasons to erase
   measured results or continue collecting unbounded exploratory data.

## 10. Agent-profile proposal

Draft: `reports/partners/agent-profile.draft.json`. It declares the shopping MCP service and
catalog search/lookup plus the Shopify global extension at version `2026-08-25`. It declares
no checkout, payment or location capabilities. The extension includes its base capabilities.

This is valid JSON and follows the documented example's structure, but has not been accepted
by a live negotiation under our own URL. The lead will need to host it at an actual public HTTPS
URL returning JSON and set that URL in product configuration. No hosting domain is invented here.
The current probe continues to use Shopify's example profile, as allowed for exploration by
our seat guide; that example must not become the production profile.

Sources: [profile setup](https://shopify.dev/docs/agents/get-started/profile) and
[documented profile example](https://shopify.dev/ucp/agent-profiles/examples/2026-08-25/valid-with-capabilities.json).

## 11. Proposed partner-record mapping

This proposal respects the existing contracts in `src/nackshop/contracts/partners.py`.
It does not modify shared schemas or implement the production client.

| Existing field | Proposed source / handling |
| --- | --- |
| `PartnerProduct.partner_id` | Preserve the returned product ID; never substitute title similarity for source identity |
| `title` | Returned product title, treated as untrusted merchant/catalog data |
| `image_url` | An associated returned image URL, or `None` when absent; display with that product |
| `source` | Actual source attribution; a group containing mixed sources needs a lead decision because this field is singular |
| `attributes` | A small normalized set of meaningful string attributes, such as model/color/size/package quantity when supported; do not dump raw MCP JSON |
| `offers` | Merchant offers attached to the source group; preserve variant and seller identity internally before any duplicate review |
| `PartnerOffer.merchant` | Returned seller name, with documented fallback to domain; do not invent a merchant |
| `price`, `currency` | Validate positive finite price and explicit currency; retain integer minor-unit amount internally, convert with the appropriate currency exponent; unknown currency handling must be explicit |
| `condition` | `new` -> `new`, `secondhand` -> `used`, absent/conflicting -> `unknown`; a title alone does not establish verified refurbishment |
| `url` | Returned attributed product/variant URL; preserve attribution parameters; do not construct a checkout action |
| `inferred_fields` | Include `condition` when derived from Shopify's inferred label; keep generated/normalized attributes visibly distinguishable from merchant facts |
| `PartnerReport` | `query_understood`, bounded normalized `records`, factual `text`, timezone-aware `created_at`, actual `catalog_calls`; server handles signing |

Proposed internal, per-run provenance fields: original product/variant/seller IDs, seller product
ID, source, raw amount/currency, retrieval time, field-level inference tags and the associated
merchant URL. Retain these only as needed for the live response, with appropriate expiry; do not
create a standing merchant database. A stable identical source-offer ID can remove an exact
repeat. Identical titles or same seller/price with different offer IDs require review rather
than automatic merging. Multiple offers from one seller are not multiple independent sellers.

**Note for the lead:** the current `PartnerOffer` lacks explicit offer/seller IDs and retrieval
time; product-level inferred-field provenance is also not first-class. Decide whether to add
these to shared contracts or keep a bounded private provenance map. The `Listing`/`PriceStats`
currency gap described earlier still needs a shared decision before partner prices flow into
statistics. In the meantime, never combine currencies, new/used, bundles/bare tools or listing
years. No production stubs or shared contracts were changed for this exploration.

## 12. Terms review and implementation implications

Reviewed December 8, 2026. The API terms page states its last update was October 7, 2026.
This review identifies project constraints; it does not establish legal clearance.

[Catalog usage guidance](https://shopify.dev/docs/agents/catalog#usage-guidelines) limits
price/availability caching to 10 minutes and product metadata/Shopify-CDN images to 24 hours.
Keep merchant/source attribution and associated product links. Do not build a standing catalog,
redistribute bulk records or reuse results for model training. This is why the probes retain
measurements rather than persistent merchant-response fixtures. Runtime cache expiry and report
retention need explicit implementation, not an expiry label alone.

[API License and Terms of Use](https://www.shopify.com/legal/api-terms), especially sections
2.3, 6, 7 and 13:

- Section 2.3.4 restricts monitoring/benchmarking access. The lead should reconcile the assignment's
  latency requirement with this clause; describing a measurement as exploratory is not an exemption.
- Sections 2.3.14 and 2.3.24 restrict systematic collection and model creation/training/improvement.
  Do not turn live records into reusable ML evaluation/training fixtures without resolving permission.
- Source attribution, access controls and API limits must be respected; checkout is outside our scope.
- Third-party handling, privacy/security and deletion obligations affect LLM forwarding and storage.
  Zero-retention routing alone does not settle those obligations.
- Access can be changed, suspended or terminated. Our application must handle unavailability honestly.

**Note for the lead:** resolve the tension between recorded-response fixtures/model evaluation
in the seat guide and current data-use restrictions. The added harness tests use entirely synthetic
records. Also confirm the disclosure/consent and service-provider arrangements before deployment.
These are recorded issues, not messages sent to Shopify or teammates.

## 13. Completion checklist and validation

| First-mission requirement | Reviewed result |
| --- | --- |
| 20+ text searches across departments, including six required examples | Primary 20 queries / 195 previews reviewed; 22 distinct text strings including supplemental probes |
| Per-call latency, every observed field, presence and inference | Primary metrics, 19-call table, all-195 coverage, 172-path field appendix and inference caveats |
| Grouping/bundles/refurbished/variants/accessories | Concrete preview examples and three detail checks; a five-seller detail corrects the search-only inference; exact merchant equivalence remains unverified |
| Images | Three actual product photos; six successful searches; recovery ranks and explicit limits documented |
| Price/rating/color/3D and pagination | All exercised; rating/3D consistent, price/color unresolved, pagination overlaps measured |
| Surprises | Hidden multi-seller detail, mixed currencies even with USD context, overlap, limited filter evidence, accessories and identity mismatches |
| Agent profile and partner-record field list | Drafted; production hosting and shared-contract decisions remain with the lead |
| Terms | Reviewed with data-use, retention, third-party and benchmarking limitations |
| First-mission PR | Exploration report ready for review; remote submission remains pending |

The first-mission research deliverable covers all requested topics. This is not a claim that
all API filters meet production requirements or that the five implementation stubs are complete.
Open price/color questions should travel with the report into implementation and lead review.

Validation on December 8, 2026: `make lint` passed. `make test` reported **1086 passed,
90 skipped, 2 failed**, including all 21 new harness tests passing. Both failures are the same
pre-existing `tests/unit/test_guards.py` cases that cannot bind localhost in this restricted
agent environment (`PermissionError`). No shared tests were changed; the full suite must be
rerun in the ordinary terminal/CI before declaring it green. Folder checks and draft JSON
validation also passed.

`make progress SEAT=kevin`: pricing 0 passed / 0 failed / 19 STUB skips / 3 stubs;
partners 0 passed / 0 failed / 4 STUB skips / 2 stubs. These remain later implementation work.

All 19 supplemental live requests were successful; no paid-model calls were made. Original
measurements are retained unchanged, including their review-required status. The field appendix
was generated from those saved measurements, not regenerated by querying Shopify again.

Technical references reviewed:

- [Global Catalog MCP](https://shopify.dev/docs/agents/catalog/global-catalog)
- [Global Catalog extension](https://shopify.dev/docs/agents/catalog/global-catalog-extension)

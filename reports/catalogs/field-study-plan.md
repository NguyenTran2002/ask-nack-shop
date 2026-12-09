# Field-combination study: plan (Catalogs seat, for scoring by the Retrieval seat)

**Question (ARCHITECTURE.md Section 10, decision "which fields go into the document"):** which
fields should `render_document` include by default? The document is what gets embedded,
keyword-indexed and read by the model, so the answer has to be measured, not guessed.

**Who does what.** I define the variants (below, in code); Adi's Recall@k harness scores them; I
pick the final mix from his numbers and set `DEFAULT_FIELDS`. Nothing here needs a paid call from
me; the scoring needs Adi's Voyage embeddings (free allowance) and his query set.

## 1. The variants (`nackshop.catalogs.field_study.VARIANTS`)

```python
from nackshop.catalogs.document import render_document
from nackshop.catalogs.field_study import VARIANTS, BASELINE

for name, fields in VARIANTS.items():
    text = render_document(record, color, fields)   # embed this
```

| Variant | Fields | Question it answers |
| --- | --- | --- |
| `v01_title` | title | the floor: is a title enough? |
| `v02_title_category` | + category | does the category path help? |
| `v03_title_about` | + about (no category) | do bullets help without category? |
| `v04_title_category_about` | title, category, about | **baseline** (today's `DEFAULT_FIELDS`) |
| `v05_plus_description` | baseline + description | does the cleaned Technical Details text help? |
| `v06_plus_specs` | baseline + specs | do dimensions, weight, model number help? |
| `v07_plus_color` | baseline + color | do model-judged colors help colour queries? |
| `v08_plus_price_age` | baseline + price, age | do price and age text help? (they are also filter fields) |
| `v09_all` | everything | the ceiling, and a check that more is not worse |

Photo is a separate vector the harness adds to every variant (ARCHITECTURE.md Section 10 lists
"photo" in the ladder; it is Adi's channel, not a document field). There is no brand variant: the
2020 catalog has no brand, so it would equal the baseline.

Sizes of every variant's documents, measured on the real catalog, are in
`field-study-sizes.md` (the default mix has a median of 413 characters; `v09_all` reaches 15,255).

## 2. Protocol for the harness (suggestions for Adi; his call)

- **Catalog:** the 2020 project catalog (10,001 products). It is the only one with colors, and the
  one the assignment grades. Real records: `build_project_records` on `data/raw/2020/0000.parquet`;
  colors: `manifests/colors-project-2020.jsonl`.
- **Same everything else:** one embedding model, one dimension (his choice from his own
  dimension study), one query set, one k. Only the document text changes.
- **Queries must not be built from the field being tested.** If queries are written from titles,
  `v01_title` wins by construction. Write or sample queries the way a shopper would (colour,
  use, age, price words, a vague description) and keep them out of the documents.
- **Two query kinds, scored separately:** text queries, and text queries that name a field's
  content (a colour, an age, a price level), so a field that only helps one kind is visible.
- **Metrics:** Recall@1, @5, @10 and MRR, per variant, text channel only, plus the keyword-search
  numbers if the keyword index uses the same document (specs add `ASIN:` and model numbers, which
  help exact-code queries and may hurt vague ones).
- **Report the spread, not only the winner.** With a small query set, differences of a point or
  two are noise; Adi's set size decides how small a difference is believable.

## 3. How I will decide (quality, then cost, then speed; CLAUDE.md)

1. Keep the variants whose Recall@5 and MRR are within noise of the best.
2. Among those, take the one with the **fewest fields**, then the **shortest documents**.
3. Fields that are also database filters (price, age, brand, colour) go in the text only if they
   help text queries; otherwise the filters already cover them.
4. Check one thing by hand: the winner's documents for ten random products, including a sparse
   one, read like something a shopper could have said.
5. Set `DEFAULT_FIELDS` in `src/nackshop/catalogs/document.py` (my file), re-run the acceptance
   tests, and note the numbers in the pull request.

## 4. Known risks the numbers should be read against

- **Duplicates:** 40 of 10,001 default documents are identical text (colour or size variants),
  and 109 products share a main photo, so some "misses" are really ties. Adi's harness should
  count a hit on any identical document, or say how it counts them.
- **`description` can be very long** (max 14,797 characters in `v05`). If it helps, a length cap
  would be the next experiment; it is not built in because the study should decide.
- **2023 is not in the study:** the study runs on the 2020 catalog because that is the graded
  one, its queries and photos are the ones Adi has, and its documents are half as long. The 2023
  color table has landed since (`manifests/colors-extended-2023.jsonl`), so the same variants
  could be run there; 2023 documents are about twice as long (default mean 1,088 characters). If 2023 search quality needs its own mix, that is a later
  follow-up with its own queries; the same variants apply.
- **Colors are model-judged** (`colors-v1-zero-shot`, 9,760 of 10,001 products have a primary
  colour); `v07` measures the value of a model's judgment, and the document labels it as such.

## 5. What is blocked

Only the scoring: it needs Adi's index builds and query set (his `retrieval` seat). Everything on
my side is ready: the variants, the document builder, the real records and the size table.

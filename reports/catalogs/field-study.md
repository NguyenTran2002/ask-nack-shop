# Field-combination study: results and decision (2020 catalog)

December 9, 2026. Plan: `field-study-plan.md` (variants, protocol, decision rule). Script:
`scripts/field_study_recall.py`. Queries: `field-study-queries.jsonl`.

## The answer

**`DEFAULT_FIELDS` = `v09_all`, every field:** title, category, about, description, specs, price,
age, brand, color (brand is empty in 2020). It is the plan's own pick: under its decision rule
(Section 3, steps 1 and 2) it is the only one of the nine planned variants within noise of the best.

- Against today's default (`v04`: title, category, about), on 600 text queries: Recall@1 0.693
  against 0.642, Recall@5 0.895 against 0.848, Recall@10 0.942 against 0.890, MRR 0.781 against
  0.730. Every paired 95% interval is above zero (table below).
- The ablation shows where the gain comes from: description and color each help; specs, price and
  age add nothing measurable here.
- **A post-hoc candidate, pending confirmation: `v10_plus_description_color`** (the baseline plus
  description, color and brand; no specs, price or age). It was designed after the nine had been
  scored, on the same queries. It is within noise of `v09_all` (text: Recall@5 -0.005, interval
  -0.017 to +0.005; MRR -0.002, -0.011 to +0.007), with six fields and documents a fifth shorter.
  But every point estimate favours `v09_all`, and its selection was not blind. Re-score both on
  the Retrieval seat's held-out queries once they are shared (`score --queries <file>`, free: every
  document vector is cached) before switching.
- **`v10` drops specs, which these queries cannot measure.** Queries written from photos almost
  never name a dimension, a weight or a model number, so "specs add nothing" describes this query
  source, not shoppers who type a model number. The held-out queries are also written from photos,
  so they won't settle specs either; only a set of exact-detail queries would.

## What was measured

- **Catalog:** the 10,001 records of the 2020 catalog (`build_project_records`), with the committed
  color table. Each variant renders every product's document with `render_document(record, color,
  fields)`.
- **Embeddings:** Voyage `voyage-multimodal-3.5` at 512 dimensions (the Retrieval seat's choice),
  documents as `document`, text queries as `query`, photos as images. Exact cosine over the whole
  catalog, in memory: no Atlas (`reports/retrieval/recall.md` shows Atlas matches exact search).
- **Index: the documents alone** (the plan's "text channel only"). The photo vector is identical
  for every variant, so leaving it out isolates what the text contributes.
- **Text queries (600, the headline).** The Retrieval seat's held-out text queries live only on
  Adi's machine (`data/heldout/`, git-ignored), and regenerating them needs a paid OpenRouter run,
  which this study was not allowed. So a substitute set was written the same way: a vision model
  (Claude Opus 5.5, in this session) looked at each product's main photo with no catalog text, on
  numbered contact sheets, and wrote what a shopper might type, following the Retrieval seat's
  prompt (`textqueries.PROMPT`: 4 to 14 words, what is visible, a brand only if printed). Median 6
  words, for example "toddler fluffy pink and purple unicorn costume". The 600 products are a
  seeded sample (seed 32027) of the 9,871 whose main photo no other product shares.
  - The writer was not blind: it was the agent running the study, so it knew the variants and that
    color was being tested.
  - It worked from thumbnails of about 240 px, 30 to a sheet (`sheets` draws them).
  - 8 of the 600 queries are shorter than the prompt's 4-word minimum (for example "fluxx card
    game").
  - About two thirds of the headline gain comes from the 40% of queries that name a color (`v09_all`:
    64% of its Recall@5 gain; `v10`: 72%). With real shopper queries the gain may be about half.
- **Photo queries (2,000, a check).** Each sampled product's own main photo, searched against the
  document index. This shows how well each variant's text describes what the product looks like,
  which is the part a document contributes to a photo search.
- **Scoring:** the Retrieval seat's harness (`nackshop.retrieval.evaluation`). Lenient, the
  headline, also counts a product whose baseline (`v04`) document is identical to the target's
  (recall.py's rule for the document index, held fixed across variants so none gets a looser
  rule). Strict needs
  the target itself. Strict differs from lenient by 0.002 or less everywhere. Wilson intervals for
  recall, bootstrap for MRR, and paired bootstrap (2,000 resamples) for differences.

## Text queries (600), lenient

| Variant | Fields | Mean chars | Recall@1 | Recall@5 | Recall@10 | MRR |
| --- | --- | ---: | --- | --- | --- | --- |
| v01_title | 1 | 68 | 0.595 (0.555-0.634) | 0.795 (0.761-0.825) | 0.847 (0.816-0.873) | 0.690 (0.657-0.722) |
| v02_title_category | 2 | 137 | 0.607 (0.567-0.645) | 0.802 (0.768-0.832) | 0.863 (0.834-0.889) | 0.697 (0.664-0.728) |
| v03_title_about | 2 | 451 | 0.632 (0.592-0.669) | 0.843 (0.812-0.870) | 0.895 (0.868-0.917) | 0.723 (0.693-0.753) |
| **v04 (baseline)** | 3 | 521 | 0.642 (0.603-0.679) | 0.848 (0.817-0.875) | 0.890 (0.862-0.913) | 0.730 (0.702-0.759) |
| v05_plus_description | 4 | 1,084 | 0.650 (0.611-0.687) | 0.868 (0.839-0.893) | 0.913 (0.888-0.933) | 0.742 (0.714-0.769) |
| v06_plus_specs | 4 | 744 | 0.642 (0.603-0.679) | 0.853 (0.823-0.879) | 0.895 (0.868-0.917) | 0.733 (0.703-0.761) |
| v07_plus_color | 4 | 572 | 0.672 (0.633-0.708) | 0.885 (0.857-0.908) | 0.920 (0.896-0.939) | 0.766 (0.737-0.793) |
| v08_plus_price_age | 5 | 569 | 0.640 (0.601-0.677) | 0.852 (0.821-0.878) | 0.897 (0.870-0.919) | 0.732 (0.703-0.760) |
| **v09_all (the pick)** | 9 | 1,406 | 0.693 (0.655-0.729) | 0.895 (0.868-0.917) | 0.942 (0.920-0.958) | 0.781 (0.753-0.806) |
| v10 (post-hoc candidate) | 6 | 1,135 | 0.690 (0.652-0.726) | 0.890 (0.862-0.913) | 0.942 (0.920-0.958) | 0.779 (0.751-0.805) |

Paired difference against the baseline (mean, 95% interval):

| Variant minus v04 | ΔRecall@1 | ΔRecall@5 | ΔRecall@10 | ΔMRR |
| --- | --- | --- | --- | --- |
| v01_title | -0.047 (-0.075 to -0.018) | -0.053 (-0.077 to -0.030) | -0.043 (-0.063 to -0.027) | -0.041 (-0.060 to -0.021) |
| v02_title_category | -0.035 (-0.063 to -0.008) | -0.047 (-0.067 to -0.028) | -0.027 (-0.043 to -0.010) | -0.033 (-0.051 to -0.016) |
| v03_title_about | -0.010 (-0.027 to +0.008) | -0.005 (-0.018 to +0.008) | +0.005 (-0.007 to +0.017) | -0.007 (-0.017 to +0.005) |
| v05_plus_description | +0.008 (-0.013 to +0.030) | +0.020 (+0.007 to +0.033) | +0.023 (+0.008 to +0.040) | +0.011 (-0.002 to +0.024) |
| v06_plus_specs | +0.000 (-0.013 to +0.012) | +0.005 (-0.005 to +0.015) | +0.005 (-0.005 to +0.015) | +0.003 (-0.005 to +0.010) |
| v07_plus_color | +0.030 (+0.008 to +0.052) | +0.037 (+0.018 to +0.053) | +0.030 (+0.015 to +0.047) | +0.035 (+0.021 to +0.050) |
| v08_plus_price_age | -0.002 (-0.018 to +0.013) | +0.003 (-0.005 to +0.013) | +0.007 (-0.002 to +0.017) | +0.002 (-0.007 to +0.010) |
| v09_all | +0.052 (+0.028 to +0.077) | +0.047 (+0.030 to +0.065) | +0.052 (+0.033 to +0.072) | +0.051 (+0.035 to +0.067) |
| v10 (post-hoc candidate) | +0.048 (+0.023 to +0.073) | +0.042 (+0.023 to +0.060) | +0.052 (+0.033 to +0.072) | +0.048 (+0.032 to +0.065) |

Against the best (`v09_all`), none of the other planned variants is within noise on both Recall@5
and MRR. `v07_plus_color` comes close on Recall@5 (-0.010, -0.025 to +0.003) but not on MRR (-0.015,
-0.029 to -0.003), Recall@1 or Recall@10. The post-hoc `v10` is within noise on both.

**Color, split out.** 240 of the 600 queries name a color. On those, color in the text is worth
about 8 points of Recall@5 (`v07` +0.083 over `v04`). On the 360 that name none, `v07` equals `v04`
(+0.006, -0.006 to +0.019). `v09_all` still gains there (Recall@5 +0.028, +0.011 to +0.044; MRR
+0.027, +0.010 to +0.045); `v10` gains on MRR (+0.024, +0.006 to +0.042) with Recall@5 borderline
(+0.019, +0.000 to +0.039). The description helps on its own.

## Photo queries (2,000 main photos), lenient

| Variant | Recall@1 | Recall@5 | Recall@10 | MRR |
| --- | --- | --- | --- | --- |
| v04 (baseline) | 0.683 (0.662-0.703) | 0.862 (0.846-0.876) | 0.915 (0.902-0.927) | 0.764 (0.749-0.779) |
| v05_plus_description | 0.703 (0.683-0.723) | 0.876 (0.861-0.890) | 0.924 (0.912-0.935) | 0.781 (0.766-0.796) |
| v07_plus_color | 0.747 (0.727-0.766) | 0.907 (0.894-0.919) | 0.942 (0.931-0.951) | 0.818 (0.804-0.831) |
| v09_all | 0.750 (0.730-0.768) | 0.908 (0.895-0.920) | 0.946 (0.935-0.955) | 0.820 (0.806-0.834) |
| v10 (post-hoc candidate) | 0.744 (0.724-0.762) | 0.909 (0.896-0.921) | 0.945 (0.934-0.954) | 0.818 (0.805-0.832) |

The other variants rank as they do for text: `v01` and `v02` lowest, `v03`, `v06` and `v08` at or
just below the baseline. `v07`, `v09_all` and `v10` are within noise of each other. The rule on
photo queries alone would take `v07`, but `v07` fails the text queries' MRR test, so among the
planned variants `v09_all` is the only one within noise of the best on both kinds. The color result
here is partly circular: the color was judged by a model from this same photo.

## Decision, by the plan's rule (Section 3)

1. **Within noise of the best on Recall@5 and MRR, among the nine planned variants (text
   queries):** `v09_all` alone. `v07` comes closest but fails the MRR test (-0.015, -0.029 to
   -0.003). On photo queries `v07` and `v09_all` tie.
2. **Fewest fields, then shortest:** with one variant left, `v09_all`.
3. **Filter fields go in only if they help text queries:** price and age did not help here (`v08`
   equals `v04`), and color did (about 8 points of Recall@5 on color queries). `v09_all` carries
   price and age anyway, as the planned winner; they cost nothing at query time, because the agent
   never reads the document and filters use the database fields. The leaner `v10` follows step 3
   and is the candidate above.
4. **Hand check:** below; it passes.
5. **The lead's ruling (December 9):** build 2020 with `v09_all`; keep `v10` as a candidate, to
   switch to only if it holds on the held-out queries (a rebuild from the cache, no new embeddings).

## Hand check: ten `v09_all` documents

Drawn by `handcheck --variant v09_all` (seeded): nine at random, and one from the documents with
the fewest lines. All ten read cleanly: one labelled line per field, in a fixed order; no "nan" or
"None"; prices with their listing year; the color always carries its "judged by a model" label.

| Product | Chars | Notes |
| --- | ---: | --- |
| B06XCQJV8Y Manhattan Toy Winkel monkey teether | 2,659 | Long marketing description; "Style:Monkey" glued to its start |
| B00845S4CO Prime Bomb card game | 1,329 | Description repeats the bullets |
| B01LI7DNEI Loopeez fidget toy | 1,169 | "Size:regular" prefix; the description already holds the model number |
| B07P5PN64C Bachmann HO diesel locomotive | 491 | No description or specs; reads like a listing |
| B07FFS69D2 Automoblox Mini X11 | 1,455 | Clean |
| B0019HZBIY Oktoberfest centerpiece | 326 | Thin, generic bullets ("High Quality") |
| B074CC9FYP Aurora YooHoo mini monkey | 957 | Description is brand boilerplate; specs spaceless ("ProductDimensions:5x5x5inches", "ShippingWeight:…(Viewshippingratesandpolicies)") |
| B07SRXRY89 Zvezda Boeing 737 model kit | 1,264 | Description mostly brand boilerplate |
| B01FUUEXYI Sauder bin bookcase | 1,080 | "Color:Salt Oak" prefix; model color "beige" agrees |
| B0041PVYVY QUIZMO math game (sparse) | 231 | Title, category and price only (no bullets, no photo color); 7 documents are this short |

Quirks for the Catalogs seat, none blocking:
- the 2020 description often starts with a glued variant tag (`Style:`, `Size:`, `Color:`,
  `Number of Items:`);
- some descriptions are brand boilerplate;
- the specs keep the 2020 file's missing spaces and its "(View shipping rates and policies)" text,
  and the shipping weight is noise for search.

A length cap on the description (the plan's "next experiment") was not tried. The same check on
`v10` (`handcheck --variant v10_plus_description_color`) reads as cleanly; its sparse example is
title plus color only.

## What it costs

- **Voyage, this study** (one account, the lead's key; pricing checked on Voyage's pricing page on
  December 9: $0.12 per million text tokens and $0.60 per billion pixels for
  `voyage-multimodal-3.5`, with the first 200M text tokens and 150B pixels free per account):
  **15,524,366 text tokens (7.8% of the free tokens) and 422,503,424 pixels (0.28%)**, in 1,515
  requests with no rate-limit retries. Nothing was charged.
- Tokens per variant, counting only texts not already embedded for an earlier variant (an
  identical document is embedded once): v01 171,856; v02 321,546; v03 1,055,744; v04 1,140,038;
  v07 1,338,324; v08 1,401,820; v06 1,798,081; v05 2,328,598; v09 3,568,501; v10 2,395,835. The 600
  text queries: 4,023. The 2,000 photos: 422,503,424 pixels.
- Voyage's token count came out within 2% of characters / 4 (v01: 171,856 against 168,904; v09:
  3,568,501 against 3,514,931). Its pixel count matched width x height within 0.02%.
- **For the builds** (the build runner's dry run, on the Retrieval seat's compact layout):
  - 2020 at `v09_all` needs no text tokens: all 9,994 distinct documents are already in this
    study's cache, which the build reads. Its 7,914 remaining photos are 1.64B pixels (1.1%).
  - 2023 at `v09_all` is about 38.3M tokens (19.2%), against 28.5M (14.2%) for `v10` and 20.7M
    (10.4%) for `v04`. Decide 2023's mix separately.
- **Storage no longer depends on the fields:** the compact layout stores the record, not the
  rendered document. The 2020 catalog comes to about 36 MB; 2023 to about 315 MB, documents plus
  `_id` indexes.

## Limits and follow-ups

- **The queries are a substitute.** They come from one model reading the main photo, not real
  shoppers and not the Retrieval seat's held-out set. The comparisons between variants are the
  result; the absolute numbers are a guide. With Adi's held-out text queries, `score --queries
  <file>` re-scores every variant at no cost, because the document vectors are cached. Expect the
  color effect to shrink there: his queries come from a different photo of the product than the
  one the color pass judged.
- **600 queries** resolve differences of about 2 points of Recall@5 between variants (paired), not
  less.
- **2023 was not studied** (no 2023 queries). Its documents are about twice as long and carry
  brands.
- **Downstream measurements to redo after the change:**
  - `VOYAGE_512_FLOORS`, the relevance floor, was measured on the old default fields
    (`reports/retrieval/cutoff.md` says to re-measure when they change).
  - The Retrieval seat's document-index tables in `recall.md` are stale too.
  - `recall.py`, `ties.py` and `atlas_check.py` tie documents by `render_document(r)` with the
    default fields, so their numbers shift.

## Reproduce

```
S=reports/catalogs/scripts/field_study_recall.py; C=<a cache folder>
uv run python $S sample --cache $C              # the seeded samples
uv run python $S embed-docs --cache $C          # Voyage: every variant's documents
uv run python $S embed-queries --cache $C --queries reports/catalogs/field-study-queries.jsonl
uv run python $S embed-photos --cache $C        # Voyage: 2,000 photos
uv run python $S score --cache $C --queries reports/catalogs/field-study-queries.jsonl --out t.md
```

`sheets --cache $C --out <folder>` draws the numbered contact sheets the queries were written from;
`handcheck --cache $C --variant v09_all` prints the hand check's ten documents.

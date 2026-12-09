# Photo queries on the 2020 catalog: CLIP against Voyage, 512 against 1,024 dimensions

Retrieval seat (Adi), December 9, 2026. Text queries are not measured yet (see "Not measured").

## What was measured

- **Catalog:** the 10,001 products of the 2020 catalog. Each has a document (Cecilia's
  `render_document`, default fields) and, for 9,962 of them, a main photo.
- **Queries:** 999 held-out photos. Each is a *different* photo of the same product (taken from the
  raw `Image` field), never one of the catalog's main photos. The target is that product.
- **Setups:** OpenAI CLIP ViT-B/32 (512 dimensions; the baseline), and Voyage
  `voyage-multimodal-3.5` at 512 and at 1,024 dimensions. Each setup embeds the queries and the
  catalog with its own model. Photos go to Voyage as bytes.
- **Indexes:** `photos` (main photos only), `docs` (document text only) and `both` (a product keeps
  the better of its two scores, which is what `AtlasRetriever` does).
- **Scores:** Recall@1/5/10 and MRR over the whole catalog ranking, with 95% intervals (Wilson for
  recall, bootstrap for MRR). Ranks are exact cosine, computed in memory over every product.
- **Ties:** *lenient* counts a result that is indistinguishable from the target as a hit (products
  with identical main-photo bytes; for `docs`, identical document text). *Strict* needs the target
  itself. Lenient is the headline, strict is beside it in the full output.
- **Queries left out of the headline:** 83 of the 999 held-out photos are byte-identical to another
  query's photo (16 distinct photos; the largest is one MightySkins product-detail image used by 39
  products). No search can tell which product was meant, and they score 2% (Voyage) and 0% (CLIP) at Recall@1.
  The headline uses the other 916; the table for all 999 follows.

## Headline: lenient, 916 queries with a unique photo

| Setup | Recall@1 | Recall@5 | Recall@10 | MRR |
| --- | --- | --- | --- | --- |
| CLIP, photos | 0.436 (0.404-0.468) | 0.572 (0.540-0.604) | 0.617 (0.585-0.648) | 0.499 (0.469-0.528) |
| CLIP, docs | 0.192 (0.168-0.219) | 0.352 (0.321-0.383) | 0.432 (0.401-0.465) | 0.274 (0.250-0.299) |
| CLIP, both | 0.436 (0.404-0.468) | 0.572 (0.540-0.604) | 0.617 (0.585-0.648) | 0.499 (0.469-0.528) |
| Voyage 512, photos | 0.669 (0.638-0.699) | 0.791 (0.764-0.817) | 0.835 (0.810-0.858) | 0.727 (0.702-0.753) |
| Voyage 512, docs | 0.590 (0.557-0.621) | 0.761 (0.732-0.787) | 0.817 (0.790-0.840) | 0.667 (0.642-0.696) |
| Voyage 512, both | 0.702 (0.672-0.731) | 0.825 (0.799-0.849) | 0.864 (0.840-0.884) | 0.761 (0.737-0.787) |
| Voyage 1,024, photos | 0.671 (0.640-0.701) | 0.801 (0.774-0.826) | 0.846 (0.821-0.868) | 0.732 (0.707-0.759) |
| Voyage 1,024, docs | 0.597 (0.565-0.628) | 0.767 (0.739-0.794) | 0.820 (0.794-0.843) | 0.677 (0.653-0.705) |
| Voyage 1,024, both | 0.709 (0.678-0.737) | 0.832 (0.806-0.855) | 0.868 (0.844-0.888) | 0.768 (0.745-0.792) |

### All 999 queries (lenient)

| Setup | Recall@1 | Recall@5 | Recall@10 | MRR |
| --- | --- | --- | --- | --- |
| CLIP, both | 0.399 (0.369-0.430) | 0.528 (0.497-0.558) | 0.572 (0.541-0.602) | 0.460 (0.431-0.488) |
| Voyage 512, both | 0.646 (0.615-0.675) | 0.762 (0.734-0.787) | 0.799 (0.773-0.822) | 0.701 (0.676-0.727) |
| Voyage 1,024, both | 0.652 (0.622-0.681) | 0.767 (0.740-0.792) | 0.803 (0.777-0.826) | 0.708 (0.682-0.733) |

The strict tables, and every row of the all-queries table, come from the script (below). Strict
differs from lenient by 0.002 or less at Recall@1 for every setup: ties hardly matter for photo
queries.

## What the numbers say

1. **Voyage beats CLIP clearly.** About +27 points at Recall@1 on the full index (0.709 against
   0.436), and the intervals do not touch. CLIP's text side reads only 77 tokens, so long documents
   are cut off; that is part of the baseline.
2. **Document text helps Voyage a little and CLIP not at all.** For Voyage, `both` gains about 4
   points at Recall@1 over `photos` alone. For CLIP, `both` equals `photos` exactly: a photo is
   always far closer to another photo than to any text, so the document never wins.
3. **512 and 1,024 dimensions are almost the same.** On `both`, 1,024 is ahead by 0.7 points at
   Recall@1 (paired bootstrap 95% interval -0.4 to +1.8), 0.4 at Recall@10 (-0.4 to +1.3) and
   0.007 in MRR (+0.001 to +0.013). It wins 15 queries that 512 loses, and 512 wins 9 that 1,024
   loses. Only the MRR gap clears zero, and barely.
4. **What the misses are** (Voyage 1,024, `both`, all 999 queries): 651 find the product first,
   151 within the top 10, and 197 below rank 10. A sample of 40 of those shows that many held-out
   photos do not show the product: size charts (mostly Rubie's costumes), a "read before buying"
   notice, a brand logo, a plain box, and the shared MightySkins image. Clothing and Sports
   products miss most (45% and 36% below rank 10, against 16% for Toys). Where the photo does show
   the product, the top result is usually the same kind of item (another MightySkins drone skin,
   another Razor scooter). No sign of a hub product: the one that looked like it was the shared
   MightySkins photo repeated 39 times.

## Decision for the dimension: 512 (provisional)

Quality comes first, and the quality gap is below what the test can resolve (under a point at
Recall@1 and Recall@10). Cost is next: with 8-bit vectors, 512 dimensions halves the vector bytes
(2023 catalog: about 77 MB at 512 against about 154 MB at 1,024, for one text and one photo vector
per product, before index overhead), and halves the free-tier storage and memory the index needs.
The photo test cannot see the one case where more dimensions might matter, long text queries, so
this stays provisional until text queries are measured at both sizes.

## Cost

- Voyage 1,024: about 2.3B pixels and 1.2M text tokens (the run that crashed once, plus the resume;
  `usage.json` in that folder only counts the resumed part).
- Voyage 512: 2.29B pixels and 1.23M text tokens (`usage.json`).
- Together about 4.6B of the 150B free pixels (3%) and 2.5M of the 200M free text tokens (1%).
  Nothing was charged. CLIP ran locally.

## Not measured

- **Text queries.** They need queries not written from the indexed fields; the plan (a vision model
  writing shopper questions from photos) needs an OpenRouter key. Asked for in the note for the
  lead on PR #5.
- **Real shopper photos** (the 2023 review file) and the **2023 catalog**.
- **Field choices** for the document (Cecilia's field study) and the **relevance cutoff**.
- Exact cosine over all products, not Atlas's approximate search; the two should be compared once
  the 2020 index is built with real embeddings.

## Reproduce

```
uv run reports/retrieval/scripts/embed_catalog.py --dim 1024   # Voyage; reads VOYAGE_API_KEY
uv run reports/retrieval/scripts/embed_catalog.py --dim 512
uv run reports/retrieval/scripts/embed_clip.py                 # CLIP, local
uv run reports/retrieval/scripts/recall_photos.py --out tables.md   # no key, no network
```

Held-out photos: `reports/retrieval/scripts/heldout_photos.py` (seeded). Vectors are cached in
`data/embeddings/` (git-ignored).

# Recall on the 2020 catalog: CLIP against Voyage, 512 against 1,024 dimensions

Retrieval seat (Adi), December 9, 2026. Photo queries first, then text queries, then the decision.

## What was measured

- **Catalog:** the 10,001 products of the 2020 catalog. Each has a document (Cecilia's
  `render_document`, default fields) and, for 9,962 of them, a main photo.
- **Photo queries:** 999 held-out photos. Each is a *different* photo of the same product (taken
  from the raw `Image` field), never one of the catalog's main photos. The target is that product.
- **Text queries:** a vision model (the agent's `qwen/qwen4-35b-a3b` on OpenRouter) looked at each
  held-out photo, with no catalog text, and wrote what a shopper might type (median 7 words, for
  example "yellow toy construction crane truck with hook"). 928 photos showed the product and got a
  query; 71 (size charts, notices) were flagged and got none. The target is the photo's product.
- **Setups:** OpenAI CLIP ViT-B/32 (512 dimensions; the baseline), and Voyage
  `voyage-multimodal-3.5` at 512 and at 1,024 dimensions. Each setup embeds the queries and the
  catalog with its own model. Photos go to Voyage as bytes.
- **Indexes:** `photos` (main photos only), `docs` (document text only) and `both` (a product keeps
  the better of its two scores, which is what `AtlasRetriever` does).
- **Scores:** Recall@1/5/10 and MRR over the whole catalog ranking, with 95% intervals (Wilson for
  recall, bootstrap for MRR). Ranks are exact cosine, computed in memory over every product.
- **Ties:** *lenient* counts a result that is indistinguishable from the target as a hit. That means
  identical main-photo bytes for `photos`, identical document text for `docs`, and for `both` the
  photo rule with photo queries and the document rule with text queries. *Strict* needs the target
  itself. Lenient is the headline, strict is beside it in the full output.
- **Queries left out of the headline:** 83 of the 999 held-out photos are byte-identical to another
  query's photo (16 distinct photos; the largest is one MightySkins product-detail image used by 39
  products). No search can tell which product was meant, and they score 2% (Voyage) and 0% (CLIP) at Recall@1.
  The headline uses the other 916 photo queries (876 text queries, since 52 of the 928 are among
  the 83); the table for all queries follows.

## Photo queries

### Headline: lenient, 916 queries with a unique photo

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

### All 999 photo queries (lenient)

| Setup | Recall@1 | Recall@5 | Recall@10 | MRR |
| --- | --- | --- | --- | --- |
| CLIP, both | 0.399 (0.369-0.430) | 0.528 (0.497-0.558) | 0.572 (0.541-0.602) | 0.460 (0.431-0.488) |
| Voyage 512, both | 0.646 (0.615-0.675) | 0.762 (0.734-0.787) | 0.799 (0.773-0.822) | 0.701 (0.676-0.727) |
| Voyage 1,024, both | 0.652 (0.622-0.681) | 0.767 (0.740-0.792) | 0.803 (0.777-0.826) | 0.708 (0.682-0.733) |

The strict tables, and every row of the all-queries table, come from the script (below). Strict
differs from lenient by 0.002 or less at Recall@1 for every setup: ties hardly matter for photo
queries.

### What the photo numbers say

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

## Text queries

### Headline: lenient, 876 queries with a unique photo

| Setup | Recall@1 | Recall@5 | Recall@10 | MRR |
| --- | --- | --- | --- | --- |
| CLIP, photos | 0.296 (0.266-0.327) | 0.525 (0.492-0.558) | 0.623 (0.591-0.655) | 0.404 (0.378-0.433) |
| CLIP, docs | 0.305 (0.275-0.336) | 0.452 (0.419-0.485) | 0.518 (0.485-0.551) | 0.378 (0.349-0.406) |
| CLIP, both | 0.305 (0.275-0.336) | 0.452 (0.419-0.485) | 0.518 (0.485-0.551) | 0.378 (0.349-0.406) |
| Voyage 512, photos | 0.531 (0.498-0.564) | 0.729 (0.699-0.758) | 0.787 (0.758-0.812) | 0.621 (0.592-0.648) |
| Voyage 512, docs | 0.473 (0.440-0.506) | 0.664 (0.632-0.695) | 0.727 (0.697-0.756) | 0.566 (0.537-0.596) |
| Voyage 512, both | 0.557 (0.524-0.590) | 0.763 (0.733-0.790) | 0.813 (0.786-0.837) | 0.651 (0.623-0.678) |
| Voyage 1,024, photos | 0.540 (0.507-0.573) | 0.737 (0.707-0.766) | 0.798 (0.770-0.823) | 0.630 (0.601-0.658) |
| Voyage 1,024, docs | 0.477 (0.444-0.510) | 0.669 (0.637-0.699) | 0.744 (0.714-0.772) | 0.569 (0.541-0.598) |
| Voyage 1,024, both | 0.566 (0.533-0.599) | 0.769 (0.740-0.796) | 0.814 (0.787-0.838) | 0.657 (0.629-0.683) |

All 928 text queries, `both`: CLIP 0.288 / 0.489 at Recall@1 / @10; Voyage 512 0.526 / 0.769;
Voyage 1,024 0.534 / 0.770. The strict tables are in the script's output; strict and lenient differ
by 0.002 or less at Recall@1.

### What the text numbers say

1. **Voyage beats CLIP again, by about 26 points at Recall@1** (0.566 against 0.305 on the full
   index) and about 30 at Recall@10 (0.814 against 0.518).
2. **For text queries the photos are the better half of the index.** Against the photos alone,
   Voyage 1,024 gets 0.540 at Recall@1; against the documents alone, 0.477. The generated queries
   describe what is visible (color, type, style), and the documents carry words a shopper does not
   use. Using both adds 2.6 more points (0.566).
3. **CLIP's `both` loses information.** A text query is always closer to a document's text than to
   any photo (the usual gap between CLIP's two sides), so `both` equals `docs` exactly and drops the
   photos' better Recall@10 (0.623 with photos alone, 0.518 with both). Voyage does not have this
   problem: its `both` is at least as good as either half. A CLIP system would need its two scores
   calibrated first.
4. **512 and 1,024 dimensions are indistinguishable again.** On `both`, 1,024 is ahead by 0.9
   points at Recall@1 (paired bootstrap 95% interval -0.4 to +2.3), 0.1 at Recall@10 (-0.9 to
   +1.1) and 0.006 in MRR (-0.003 to +0.014). Every interval includes zero.

Caveats: the queries are one model's guess at shopper wording (short, descriptive, 4 to 14 words),
not real shopper text; real queries will be vaguer, longer, or name a brand, and the model
sometimes read words printed on the photo ("andy warhol"). The same model family is the agent's.
Treat the absolute numbers as a guide and the comparisons between setups as the result.

## Decision for the dimension: 512

Quality first: on 916 photo queries and 876 text queries, 1,024 dimensions is never better by more
than a point at Recall@1 or Recall@10, and almost every paired interval includes zero (only the
photo MRR gap, +0.007, clears it). Cost next: with 8-bit vectors, 512 dimensions halves the vector
bytes (2023 catalog: about 77 MB at 512 against about 154 MB at 1,024, for one text and one photo
vector per product, before index overhead), and halves the free-tier storage and memory the index
needs. So the build should use 512. The one case not tested is long, detailed text queries, which
is where more dimensions could matter.

## Atlas agrees with the exact numbers

The tables above rank every product by exact cosine in memory. The real retriever stores 8-bit
vectors and searches approximately, so `atlas_check.py` built the 2020 catalog with `build_index`
into a scratch database on local Atlas (Voyage 512, cached vectors, no cost; 10,001 products,
19,963 vectors, 39 products without a photo) and ran the same queries through
`AtlasRetriever.search`. Both sides are scored on their top 50, the most `search` returns.

| `both` index, lenient, unique photos | n | Recall@1 | Recall@5 | Recall@10 | MRR (top 50) |
| --- | --- | --- | --- | --- | --- |
| Photo queries, exact | 916 | 0.702 | 0.825 | 0.864 | 0.760 |
| Photo queries, Atlas | 916 | 0.702 | 0.825 | 0.864 | 0.760 |
| Text queries, exact | 876 | 0.557 | 0.763 | 0.813 | 0.650 |
| Text queries, Atlas | 876 | 0.557 | 0.763 | 0.813 | 0.651 |

Atlas gives the same Recall@1/5/10, and an MRR within 0.001. Its top result is the same product (or
a tied one) as the exact ranking's for 913 of 916 photo queries and 868 of 876 text queries, and
the top 10 overlap by 99.4%. A search took a median of 11 ms. The 8-bit vectors and the approximate
search cost nothing measurable here, so the index and the search are doing what they should.

## Cost

- Voyage 1,024: about 2.3B pixels and 1.2M text tokens for the catalog (the run that crashed once,
  plus the resume; `usage.json` in that folder only counts the resumed part).
- Voyage 512: 2.29B pixels and 1.23M text tokens (`usage.json`).
- The 928 text queries: 6,795 tokens at each size.
- Together about 4.6B of the 150B free pixels (3%) and 2.5M of the 200M free text tokens (1%).
  Nothing was charged. CLIP ran locally.
- Writing the queries (OpenRouter, `qwen/qwen4-35b-a3b`, 999 photos): $0.0164.

## Not measured

- **Real shopper photos** (the 2023 review file) and **real shopper text**; **the 2023 catalog**.
- **Field choices** for the document (Cecilia's field study) and the **relevance cutoff**.
- Atlas on the 2023 catalog (75,000 products, so about 150,000 vectors): the check below covers the
  2020 catalog only.
- A query that mixes a photo and text (the retriever adds the two scores).

## Reproduce

```
uv run reports/retrieval/scripts/embed_catalog.py --dim 1024   # Voyage; reads VOYAGE_API_KEY
uv run reports/retrieval/scripts/embed_catalog.py --dim 512
uv run reports/retrieval/scripts/embed_clip.py                 # CLIP, local
uv run reports/retrieval/scripts/text_queries.py               # OpenRouter; reads OPENROUTER_API_KEY
uv run --group clip reports/retrieval/scripts/embed_text_queries.py   # Voyage queries and CLIP
uv run reports/retrieval/scripts/recall.py --out tables.md     # no key, no network
make up && uv run reports/retrieval/scripts/atlas_check.py     # local Atlas agrees with recall.py
```

Held-out photos: `reports/retrieval/scripts/heldout_photos.py` (seeded). Vectors and the generated
queries are cached under `data/` (git-ignored).

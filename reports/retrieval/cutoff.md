# Relevance floor: should `search` return nothing when nothing fits?

Retrieval seat (Adi), December 9, 2026. Voyage `voyage-multimodal-3.5` at 512 dimensions, the 2020
catalog, the default document layout.

## The question

`search` used to return the best `k` products whatever the query, so a question about something the
store does not carry still got `k` unrelated hits. The agent never sees scores, only titles, so it
cannot tell a weak list from a strong one. A floor (a lowest score a product must reach) lets
`search` return an empty list, which the agent can read as "nothing in this catalog fits": the cue
to try the 2023 range or offer a partner search.

## What was measured

- **In catalog:** the 916 held-out photos and the 876 shopper queries written from them (the
  unique-photo sets of `recall.md`).
- **Out of catalog:** 200 products from 2023 departments that a toy-centred 2020 store does not
  carry (25 each from Electronics, Tools and Home Improvement, Automotive, Grocery, Beauty,
  Health and Household, Appliances, Musical Instruments; seeded). Their main photos are the
  out-of-catalog photo queries, and a model wrote 198 shopper queries from them (the other 2 did
  not show the product). Writing them cost $0.0031.
- Scores are Atlas's, (1 + cosine) / 2, of the best product on the `both` index.

## Scores

| Top score | p1 | p5 | p25 | median | p75 | p95 |
| --- | --- | --- | --- | --- | --- | --- |
| Photo, in catalog | 0.733 | 0.778 | 0.851 | 0.891 | 0.935 | 0.980 |
| Photo, out of catalog | 0.696 | 0.708 | 0.734 | 0.761 | 0.790 | 0.844 |
| Text, in catalog | 0.736 | 0.769 | 0.815 | 0.843 | 0.867 | 0.891 |
| Text, out of catalog | 0.665 | 0.684 | 0.710 | 0.732 | 0.755 | 0.788 |

The top score separates the two groups well but not cleanly: the chance that a random in-catalog
query scores above a random out-of-catalog one is 0.937 for photos and 0.974 for text. The two
distributions overlap between about 0.72 and 0.80.

## The trade-off

Each row is a floor, the same for text and photo queries. "Queries with a result" is the share of
in-catalog queries that still get at least one hit; Recall@10 is lenient and counts a target only
if it also clears the floor; "out of catalog still shown results" is the share of out-of-catalog
queries that do not get an empty list.

| Floor | Photo: queries with a result | Photo: Recall@10 (0.864 with no floor) | Photo: out of catalog still shown results | Text: queries with a result | Text: Recall@10 (0.813 with no floor) | Text: out of catalog still shown results |
| --- | --- | --- | --- | --- | --- | --- |
| 0.70 | 1.000 | 0.862 | 0.980 | 0.999 | 0.813 | 0.864 |
| **0.72** | **0.997** | **0.861** | **0.880** | **0.997** | **0.811** | **0.657** |
| 0.74 | 0.987 | 0.858 | 0.700 | 0.985 | 0.803 | 0.394 |
| 0.76 | 0.972 | 0.850 | 0.505 | 0.965 | 0.790 | 0.207 |
| 0.78 | 0.945 | 0.836 | 0.350 | 0.929 | 0.759 | 0.101 |
| 0.80 | 0.912 | 0.809 | 0.215 | 0.855 | 0.680 | 0.025 |

Every step up cuts more out-of-catalog noise and costs more real answers. Quality comes first, so
the floor is set where almost nothing real is lost: **0.72**, for both text and photo queries.
There 99.7% of in-catalog queries still get a result, Recall@10 falls by 0.3 points (photos) and
0.2 (text), and an empty list is returned for 12% of out-of-catalog photos and 34% of
out-of-catalog text queries. A higher floor would catch more, but at 0.74 it already loses
1.3 to 1.5% of real queries, and the in-catalog queries just under the floor are often the real
ones whose photo shows little of the product.

The benefit is modest and honest: the floor removes the clearest "nothing here" cases. It does not
replace the agent reading the titles, which still has to judge the weak lists that get through
(88% of out-of-catalog photos and 66% of out-of-catalog text queries).

Some "out-of-catalog" queries are not really out of catalog. The highest-scoring ones matched real
items in the 2020 store (a tambourine photo scored 0.947 against "Rhythm Band Tambourine"; an AUX
cable, a model train power supply). The floor rightly keeps those, so the cut rates above are, if
anything, a little low.

## Sorted searches need their own limit

A search sorted by price or rating takes the products that clear the floor and orders them, so
"cheapest bike helmet" returns the cheapest thing above 0.72: a bicycle bell, a Funko Pop, knee
pads and a gladiator costume helmet scored 0.73 to 0.75 against 0.83 to 0.84 for the real helmets.
The floor alone is far too loose for a sort.

`Floors.sorted_within` keeps, for a sorted search only, the products whose score is within that
much of the best one's. To choose it, 300 shopper queries (unique-photo ones, seeded) ran on the
real retriever over the 2020 catalog, sorted by price (cheapest first) and by rating, with the five
top results judged by a model from the title and category: "is this the kind of product the shopper
asked for?" (6,100 judgements, $0.037; a sample of 14 looked sensible, if a little lenient).

| `sorted_within` | Price sort: results that fit | Rating sort: results that fit | Results per query (of 5) | Queries with fewer than 5 |
| --- | --- | --- | --- | --- |
| no limit | 0.223 | 0.258 | 4.91 | 0.033 |
| 0.10 | 0.350 | 0.388 | 4.73 | 0.100 |
| 0.08 | 0.446 | 0.493 | 4.47 | 0.190 |
| 0.06 | 0.554 | 0.576 | 4.01 | 0.350 |
| **0.05** | **0.599** | **0.618** | **3.71** | **0.447** |
| 0.04 | 0.650 | 0.647 | 3.30 | 0.553 |
| 0.03 | 0.684 | 0.678 | 2.86 | 0.667 |
| 0.02 | 0.699 | 0.716 | 2.31 | 0.830 |

For reference, the plain relevance order's top five fit 0.612 of the time with this judge. With no
limit, only about a quarter of a sorted search's results fit: the sort pulls the weak matches to
the front. At **0.05** a sorted search is as good as the relevance order it is drawn from (0.599
and 0.618 against 0.612), and no limit can do better than that. The price is fewer results: 3.7 of
5 on average, and 45% of sorted queries return fewer than five. That is honest (the other products
do not fit), and the agent can say so or widen the search. A tighter limit keeps improving the fit
but returns even fewer products; 0.05 is where the sort stops making the results worse.

`VOYAGE_512_FLOORS` now includes `sorted_within=0.05`. A relevance search is not affected.

## What changed in the code

`AtlasRetriever(dbs, embedder, *, floors=None)`. `Floors(text, photo, sorted_within)` gives the
lowest score for a text query and for a photo query, and how close to the best match a price- or
rating-sorted search must stay; with `floors=None` nothing changes (the acceptance tests and
`FakeEmbedder` run without a floor). `VOYAGE_512_FLOORS = Floors(text=0.72, photo=0.72, sorted_within=0.05)` is the
measured one. With a text and a photo together, a product stays when its two scores clear their
floors on average (the margins `score - floor` sum to at least zero). A hit's `score` is still the
plain sum.

Checked end to end on local Atlas (`atlas_check.py --floors`, the real retriever with the floors
on the same queries): 913 of 916 photo queries and 873 of 876 text queries still get results;
Recall@1/5/10 is 0.702 / 0.825 / 0.861 for photos and 0.557 / 0.763 / 0.811 for text; and 24 of 200
out-of-catalog photos and 68 of 198 out-of-catalog text queries get an empty list. Those match the
tables above, which also confirms that Atlas's score is (1 + cosine) / 2.

## For the lead

Nothing is switched on yet: `build_services` has to pass `floors=VOYAGE_512_FLOORS` (with the
Voyage embedder at `dim=512`) when it builds the retriever, and the agent's instructions should
say that an empty `hits` list means the searched catalog has nothing that fits (try the other
range, or offer the partner search), not that the search failed.

A floor belongs to one embedder, one dimension and one document layout. If the model, the
dimension or Cecilia's document fields change, run `cutoff_study.py` again and update the numbers.

## Not measured

- The sorted-search limit on text and photo together, and on the 2023 catalog.
- Searches with filters (price, color, age): a narrow filter can leave only weak matches, and the
  floor then returns fewer or no hits. The floor is the same, but this has not been measured.
- Text and photo together, beyond the unit tests; the floors were measured on one kind at a time.
- Real shopper text and photos; the 2023 catalog (its own scores need their own run).

## Reproduce

```
uv run reports/retrieval/scripts/out_of_catalog_ids.py
uv run reports/retrieval/scripts/text_queries.py --photos data/images/extended \
    --ids data/heldout/outofcatalog-ids.txt --out data/heldout/text-queries-outofcatalog.jsonl
uv run reports/retrieval/scripts/cutoff_study.py          # embeds the 200 photos once; prints the tables
make up && uv run reports/retrieval/scripts/atlas_check.py --floors
uv run reports/retrieval/scripts/sorted_floor_study.py     # about 25 min; $0.04 of judging, cached
```

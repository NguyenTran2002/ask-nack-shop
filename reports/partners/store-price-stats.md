# Store price statistics

The existing `nackshop.pricing.tool.price_stats` entry point is implemented without changing
its signature, shared contracts, retrieval interfaces, or agent/API code. The existing service
builder discovers it after removal of its `@stub` marker. Kevin's five production entry points
are now implemented; live model-quality evaluation and deployment smoke checks remain separate.

**Update, December 9, 2026.** The lead's follow-ups in `b64746e` changed three things described
below as they were on December 8: store listings now reach the judge presumed new
(`STORE_CONDITION_HINT`) and colour and fit-size variants of one model count as the same product
(F38); the tool searches 30 hits and judges at most 20 listings, the target included, in one judge
call with reasoning off and a timeout inside the 15 s tool budget (F39); a judge call that fails,
times out or can't start refuses with "Couldn't compare prices right now", never "not enough
comparables" (F39). The lead's paid smoke labelled the five-listing helmet group comparable
(7.0 s, $0.0005). The real-model label check is in [judge-label-eval.md](judge-label-eval.md).
Lines below that F38 or F39 superseded are marked.

## Behavior

1. Read the requested product through `Retriever.get_products`. An absent target, contradictory
   versions of the target, or a target without one explicit listed price returns refused
   statistics without a search or a model call.
2. Search once using the target's original title, relevance ordering, and its own catalog.
   Request at most 50 hits (F39: now 30). There is no model-written query and no price
   filter that could bias the comparison toward a desired result. Shopper context is passed to the comparables judge,
   not used to rewrite prices or search bounds.
3. Keep the target and at most 49 distinct candidate IDs (F39: now 20 listings in all, the
   target included), then fetch the candidates' full
   records. Hits nominate IDs; their title and price snippets do not supply the judge's facts.
   Ignore unrequested or unavailable records and recheck the catalog on the full records.
4. Project eligible records onto the existing `Listing` shape. An exact single USD price is
   copied unchanged. Titles, catalog source and listing year are copied; `condition_hint`
   remained `None` because `ProductRecord` has no dedicated condition field (F38: now
   `STORE_CONDITION_HINT`, "presumed new"). Store source URLs
   are not sent to the judge. No brand/specification/description/image fields are invented or
   added to `Listing`; neither a hit's model-derived color nor raw extras replace title evidence.
5. If fewer than three distinct eligible records remain, refuse without spending a judge call.
   Otherwise call the existing `judge_comparables` once with the supplied client, model and
   context, then call `compute_price_stats(..., basis="new")`. This follows the existing stub's
   documented `same_new` behavior. It does not silently switch to used prices when new evidence
   is insufficient. Partner comparison already computes its separate new and used results.

The target can count toward the sample only if the judge labels it `same_new`; it is never
automatically included as a comparable. Only actual candidate IDs survive the existing judge
parser. Exact duplicates count once. Conflicting versions of a requested record refuse the
comparison, rather than allowing whichever version arrived last to set a price.
The bounded search is not an exhaustive catalog census or a market-wide price estimate.

## Conservative boundaries

| Situation | Result |
| --- | --- |
| 2020 target and 2023 alternatives | Search and retain 2020 records only; never pool years |
| 2023 target | Search the 2023 catalog and report 2023 listing prices |
| Too few records in the target's year | Refuse; do not fill the sample from another year |
| Missing candidate price | Exclude; do not use a hit price or model estimate |
| Genuine price range (`low < high`) | Exclude the candidate, or refuse if it is the target |
| Unknown condition | (superseded by F38) Store listings are presumed new; a title saying used, refurbished, renewed or open-box still decides |
| Different stated color, size or configuration | (superseded by F38) Colour and fit-size variants are the same product; capacity, amount, pack, bundle, generation or kit are not |
| Used, bundle, accessory, alternative or unclear judgment | Exclude from this tool's new-price statistic |
| Fewer than three `same_new` results | Return a reason with all numeric statistics `None` |
| Invalid/unavailable judge response | (F39) Refuse with "Couldn't compare prices right now"; no repair or retry call |
| Retrieval exception | Propagate to the existing tool runtime's error handler, not an empty successful search |

The range policy is a local conservative implementation choice: the shared `Listing` has one
scalar price, and `PriceStats` has no field that could label a lower-bound or midpoint convention.
No shared model was extended. A range is not replaced with its low end, midpoint or another
product's amount. The catalog's existing mechanical normalization remains authoritative; a
record already normalized to `low == high` is an explicit single price for this tool.

Condition/configuration decisions remain model judgments, not new rule-based classifications.
(Superseded by F38: store listings are presumed new unless the title says used, refurbished,
renewed or open-box; before F38, the missing condition evidence of store titles meant nearly
every real comparison refused.) The fixture acceptance tests script `same_new` labels for a helmet
group with different configurations; they verify the protocol and arithmetic, not whether
those scripted labels obey the real prompt. Passing them is not a measured sameness accuracy.

All store `Price` records are USD by the existing contract. This tool makes no Shopify or FX
requests, performs no inflation adjustment, and does not calculate 2020-to-2023 changes.
The main agent already attaches the listing-year note to its result. Raw judgment labels and
reasons stay out of the returned `PriceStats`; only retained IDs and computed numbers return.

## Integration and validation

Validated December 8, 2026, America/Chicago, on `kevin/pricing` after the earlier main sync.
The last fetched main reference is **1511509**, already merged as **e7bfc17**. A fresh fetch
attempt could not authenticate in the agent shell; no newer remote state is claimed.

- **41 new unit cases** cover the actual interfaces, single judge request, supplied model and
  metered routing, source-record prices, unknown condition, configuration evidence, candidate
  limits, missing/range prices, catalog-year isolation, duplicates, invalid judgments, retrieval
  failures, input preservation, and automatic discovery by the existing service builder.
- Those unit cases plus all pricing acceptance tests: **60 passed**. The two store-tool
  acceptance tests previously skipped as `STUB` now pass unchanged.
- Full `make lint test`: **1555 passed, 67 skipped, 0 failed**, 10.52 seconds. Ruff check and
  format pass for **162 Python files**. Remaining skips need local Atlas or raw datasets;
  none belongs to an unfinished Kevin entry point.
- `make progress SEAT=kevin`: pricing **19 passed, 0 failed, 0 STUB skips, 0 stubs**;
  partners **4 passed, 0 failed, 0 STUB skips, 0 stubs**.
- The latest local Retrieval implementation is still a stub; these interface tests use the
  shared `FixtureRetriever`. They prove compatibility with its contract, not a completed
  production Atlas integration.
- Synthetic inputs and scripted model responses only. Project network guards remain enabled.
  Inherited proxy variables are omitted only from offline test subprocesses, as previously
  documented. No dependency, global environment setting, shared fixture, shared test or shared
  production file was changed. **Live model/catalog/FX calls: 0. Paid cost: USD 0.** In production,
  this wrapper makes at most one chat-model call; the retriever's own embedding work, if any,
  remains separately metered by its implementation.

## Completion status

| Component | Implementation and offline checks |
| --- | --- |
| `compute_price_stats` | Complete |
| `judge_comparables` | Complete; real-model label check and few-shot comparison done December 9 ([judge-label-eval.md](judge-label-eval.md)) |
| `ShopifyCatalogClient` | Complete; hosted-profile smoke test pending |
| `run_partner_search` | Complete; real-model behavior evaluation pending |
| `price_stats` | Complete; production retrieval integration pending |
| Supporting Frankfurter conversion | Complete; original amounts and provenance preserved |

(Superseded December 9: the judge's label check and few-shot comparison are in
[judge-label-eval.md](judge-label-eval.md) and the offline partner probes in
[partner-probes.md](partner-probes.md); an independent label check by a separate agent is
pending.) Remaining evaluation work included independent model-checked label spot checks,
partner behavior probes, and measured few-shot versus zero-shot comparisons using separate
synthetic cases. Live Shopify records must not be used to tune prompts. Real catalog runs require the
hosted agent profile; paid model evaluation requires configured access and recorded cost.
No quality improvement or full live-demo readiness is claimed from scripted tests. This PR
submits the completed implementation and existing offline checks. Real-model evaluation is
deferred at Kevin's request; the lead's evaluation requirements remain outstanding. No paid
model evaluation was run and no API key, local dataset or private note belongs in this PR.

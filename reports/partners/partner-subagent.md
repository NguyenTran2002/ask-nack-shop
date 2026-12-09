# Partner subagent and two-layer report

`run_partner_search` now implements the existing shared entry point. It explores through
the supplied `PartnerCatalog`, uses the supplied metered model client for every model call,
and returns the existing `PartnerReport`. No shared contract, service builder, acceptance
test, dependency, or frontend file was edited by Kevin. The lead's changes were merged from
`origin/main` at **1511509** in merge **e7bfc17** before final validation.

## Flow and compatibility

1. The caller has already authorized partner search. The subagent receives the question,
   conversation and optional photo; historical message roles are packaged as data inside
   a user message, not promoted to system instructions.
2. The model explores with `search_catalog`. The only optional search arguments are a
   boolean to use the supplied photo and a bounded result limit. Queries must be product-only;
   color belongs in query text. Buyer/location fields, arbitrary photos/URLs, checkout tools,
   and unobserved IDs for `get_product` are rejected.
3. `get_product` reads observed product IDs before any comparison. No hidden pagination,
   automatic detail fan-out, or retry adds catalog calls. A failed or invalid detail refresh
   removes that product from current evidence; changed records invalidate earlier statistics.
4. `compare_offers` selects an observed target offer and detailed product groups. The existing
   FX adapter prepares USD inputs; the existing judge assesses comparability; existing plain
   code computes separate new/used statistics with the three-comparable minimum.
5. The model ends with the fixed `query_understood`, `text`, `partner_ids` JSON shape. Only
   observed IDs survive. Returned records retain original merchant amounts, currencies,
   selected-option evidence, inference flags, and source. Code adds quantitative sections.
   Limits and service failures still return the available report with an explanation.

The exploration prompt is a written procedure, zero-shot since December 9: its two synthetic
report-format examples did not beat the same prompt without them (7.6;
[report-format-eval.md](report-format-eval.md)), so they were removed. Since December 9 it follows F38 and the lead's rulings in F43: colour
and fit-size variants of one model count as the same product, so the subagent includes them in a
comparison; a different capacity, amount, pack count, bundle, generation or kit does not, nor do
men's and women's (or boys' and girls') versions. Missing condition never defaults to new; a
Shopify-inferred condition is still condition evidence, never described as verified.
These semantic instructions need real-model evaluation; scripted tests do not establish
classification accuracy. The shared `Listing` fields are unchanged: selected configuration
evidence reaches the judge through the existing adapter's title/condition projection.

The reference offer itself is an observed candidate, never a model-invented price. Comparison
is relative to that reference; it does not prove the chosen reference meets the shopper's
request. Identical exact merchant URLs are counted once across product groups. Contradictory
IDs or same-URL evidence refuse comparison before truncation, so a result limit cannot hide
the conflict. Different URLs for the same underlying offer are not resolved heuristically;
universal cross-merchant identity and authenticity are not established by this code.

## Currency and report evidence

The approved Frankfurter update supersedes the older handoff's unconditional no-conversion
rule. Only native USD or successfully normalized approximate USD amounts enter `Listing`,
the judge and statistics. Missing, stale, invalid or unavailable conversions exclude those
offers from comparison while preserving original-currency records. A target lacking a usable
USD amount cannot start a comparison; the model may choose another observed target.

Every computed section states the excluded count. Retained converted offers include original
amount/currency, approximate USD amount, source, rate direction, reference date and retrieval
timestamp. These are reference conversions, not merchant USD or checkout prices; shipping,
tax and payment fees are not added. USD-only fallback still requires three comparables.
Search intentionally omits the client's native-USD `price_max`: applying it before conversion
would discard foreign offers prematurely. This subagent does not implement a hard FX-aware
shopper-budget filter or claim that returned records all satisfy a budget.

Judge labels/reasons do not enter later exploration messages, final report text, or main-thread
history. Only computed statistics and retained offer evidence do. The judge receives copies,
so even an injected judge cannot rewrite trusted prices. Comparison-source records are
retained in the report even when the model's final ID selection omits them.

Model prose is optional and filtered conservatively for numeric/financial claims, URLs and
internal labels; rejected drafts use a fixed qualitative sentence. A numeric/financial model
request summary falls back to the original shopper question. This is a lexical guard, not a
semantic faithfulness or prompt-injection guarantee. Merchant text remains untrusted data.
The query filter also blocks common email/IP/phone/address/location patterns, but is not a
general-purpose location recognizer. Product-only query behavior and adversarial merchant
text still require live-model evaluation. No buyer fields are added to catalog or FX calls.

## Budgets and partial results

- The supplied `max_steps` counts exploration requests and each comparison judge invocation.
  The supplied `max_catalog_calls` counts attempted search/get calls, including failures and
  timeouts. The last step `max_steps` allows is a wrap-up without tools, so a run that
  reaches a limit still ends with the model's report; no automatic retry occurs.
- `max_listings_per_call` bounds stored product groups, offer rows in each current model
  snapshot, and judge candidates (never above 50). Tool replies are receipts; the latest
  snapshot replaces previous product evidence instead of accumulating old offer payloads.
- Additional local bounds are 96,000 serialized record bytes, 16,000 report characters,
  8,192 tool-argument characters and 16,000 final-JSON characters (F42, December 9: lowered
  from 128,000 and 24,000 so five worst-case runs plus a full cart fit the 1 MiB signed
  state). Oversized comparison sections are omitted whole, so approximate statistics cannot survive without their FX
  disclosure. The limits and report format are logged as F42 (it settles the Section 14 item).
- Catalog, model, FX and judge waiting is bounded by the remaining whole-run deadline using
  the public platform `run_bounded` helper. Late results are discarded, and no subsequent
  work starts after expiry. Python cannot cancel an already running synchronous request:
  an in-flight operation can finish later, and its model cost can be recorded later by the
  supplied meter. Existing client-level timeouts still apply. No separate model SDK client
  or routing override was introduced.
- Empty, malformed or incomplete final responses fall back to known records. Service errors
  do not leak exception bodies into the report. Programmer errors and exhausted test scripts
  are not silently converted into successful searches.

## Validation

Historical validation at the subagent milestone, December 8, 2026 (America/Chicago), after
the main-branch sync. Newer full-project results are in [store-price-stats.md](store-price-stats.md).

- **56 new unit cases** in `tests/unit/partners/test_subagent.py`, plus the lead's **4 unchanged
  partner acceptance tests**, pass. They cover protocol and original-record preservation,
  unauthorized tool arguments, common buyer-data patterns, photo sourcing, malformed final
  JSON, model-invented numbers, failed attempts, deadlines, detail freshness, duplicate offers,
  model/call/record/report limits, original currencies, USD conversion and fallback, separate
  condition statistics, and reuse of the actual metered client for the default judge.
- Full `make lint test`: **1512 passed, 69 skipped, 0 failed**, 10.07 seconds. Ruff check and
  format pass for **161 Python files**. The skips comprise the two unfinished store
  `price_stats` acceptance tests and checks requiring local Atlas or source datasets.
- `make progress SEAT=kevin`: pricing **17 passed, 0 failed, 2 STUB skips, 1 stub**;
  partners **4 passed, 0 failed, 0 STUB skips, 0 stubs**. The sole remaining production
  entry-point stub is `nackshop.pricing.tool.price_stats`.
- The earlier shared test failure is resolved by the lead's **1511509**: the stub-catalog
  check now supplies its own stub. The clean post-sync baseline, before restoring this
  subagent, passed **1452 tests, 73 skips, 0 failures**. The old failure was neither bypassed
  nor fixed by changing Kevin's production client or shared files locally.
- Tests remain offline with repository network guards enabled. Inherited proxy variables
  are removed only in test subprocesses for the previously documented optional SOCKS issue.
  Synthetic catalogs, scripted model responses and MockTransport FX responses are used.
  **Live Shopify calls: 0. Live FX calls: 0. Paid model calls: 0. Cost: USD 0.**

## Remaining work

Updated December 9, 2026. Done since: the store `price_stats` wrapper
([store-price-stats.md](store-price-stats.md)); the comparables judge's real-model label check
and few-shot comparison ([judge-label-eval.md](judge-label-eval.md)); the partner probes that
need no live partner search ([partner-probes.md](partner-probes.md)); the limits and report
format decision (F42); the report-format examples' few-shot vs zero-shot comparison, which removed
them ([report-format-eval.md](report-format-eval.md)). Still open: a real end-to-end partner smoke
and the live half of the probes, which need the hosted agent profile (the lead's deploy). Passing
offline tests establishes protocol behaviour, not live quality.

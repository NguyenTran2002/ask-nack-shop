# Comparables judge: interface implementation and evaluation status

The existing `judge_comparables` entry point now labels candidates through one supplied model
client call and returns the shared `JudgedListing` objects. This implements the protocol in
ARCHITECTURE 7.3/F26 without changing any shared contract, acceptance test, dependency, or
other seat's code.

**Update, December 9, 2026.** The lead's follow-ups in `b64746e` changed what the judge is told
(F38: store listings presumed new; colour and fit-size variants of one model are the same
product) and how it is called (F39: `run_judge`, reasoning off, bounded output, a timeout, and a
failed call reported as "couldn't compare", never "not enough comparables"). The real-model label
check and the few-shot vs zero-shot comparison are now done: see
[judge-label-eval.md](judge-label-eval.md). The procedure below is updated to F38; the offline
validation section is kept as history.

## Compatibility

- The function name, arguments, keyword-only `model`, and return type are unchanged. It uses
  the supplied `ChatClient`, including its existing metering and provider routing. No separate
  client, tool execution, repair call, or retry is introduced.
- At most 50 candidates enter one forced-JSON call. More than 50 raises before calling the
  model; empty input needs no call. Output contains exactly one judgment per input candidate,
  in input order. Unrequested IDs are discarded.
- The JSON envelope remains `{"judgments": [{"listing_id", "label", "reason"}]}`. Its strict
  response schema comes from the existing shared model and eight labels. Missing or invalid
  judgments and conflicting duplicate IDs become `unclear`; an unusable completion or
  transport failure makes the whole batch `unclear`.
- The model receives only actual `Listing` fields: `listing_id`, `title`, `price`, `source`,
  `listed_year`, `condition_hint`, and `url`. No independent brand, specifications,
  description, or image fields are assumed or added. It does not fetch URLs.
- The function leaves records and their prices unchanged. The existing statistics code
  computes the numbers from the original inputs, separates condition and listing year,
  and refuses a sample below three. Callers remain responsible for the USD price boundary.
  The previously approved Frankfurter adapter supplies USD-normalized comparison listings
  while preserving original partner offers. It is now wired into the partner loop; see
  [partner-subagent.md](partner-subagent.md).

## Classification procedure

The prompt compares identity and purchased configuration before the candidate's condition.
Titles, condition hints, URLs, and shopper context are untrusted data, not instructions.
Context may establish what alternative satisfies a need, but never changes prices or rules.

| Existing label | Evidence required by the prompt |
| --- | --- |
| `same_new` | Same product (colour and fit-size variants); new: a store listing presumed new, or a partner offer whose condition (stated or Shopify-inferred) or title says new |
| `same_used` | Same product (colour and fit-size variants), with affirmative used/refurbished evidence |
| `same_bundle` | Target product included, but extra items, package contents, or quantity differ |
| `comparable` | A different item supported as a suitable functional alternative |
| `different_model` | Known model, generation, or configuration difference without established suitability |
| `accessory` | A part, accessory, consumable, or replacement rather than the target product |
| `not_comparable` | Clearly unrelated or incompatible category/purpose |
| `unclear` | Missing or conflicting evidence needed for a decision |

Colour and size variants of one model (another colour, or a fit size such as S, M, L, a shoe or
a helmet size) are the same product (F38). A different capacity or amount, pack count, bundle,
generation or kit is not, nor are men's and women's (or boys' and girls') versions of a model
(F43, amending F38). Store listings are presumed new unless the title says used, refurbished,
renewed or open-box. A partner offer with no condition evidence is `unclear`, never new; a
Shopify-inferred condition still counts as condition evidence, disclosed as inferred (F43). The
target, which the price tools always send among the candidates, follows the same rules: a
renewed store target is `same_used` (F43). An accessory or unrelated product need not have a
condition hint to receive its label. Catalog year is not release generation; low price does not
establish condition or authenticity. Source condition claims, including Shopify's inferences,
are not independent verification. An identical kit can be the same product; normal included
components do not create a different bundle.

These are instructions to the model, not a claim that code can guarantee semantic decisions.
The parser validates structure, IDs, and labels; it cannot prove a model's stated evidence.

## Offline validation

Historical checks at the judge implementation milestone, against `kevin/pricing` based on
fetched `origin/main` at `eb81459`, December 8, 2026 (Chicago). The completed implementation's
latest checks and zero-stub seat progress are in [store-price-stats.md](store-price-stats.md).

- 50 new synthetic unit cases cover protocol/schema compatibility, missing/invalid/duplicate
  judgments, incomplete/refused/tool-call responses, transport failures, input preservation,
  the real statistics function, and the existing metered client's routing and ledger.
- All five unchanged judge acceptance tests pass. The combined pricing and partner unit
  checks plus pricing acceptance tests: **144 passed, 2 STUB skips** (`price_stats`).
- Full `make lint test`: **1356 passed, 73 skipped, 0 failed**; Ruff check and format check pass
  for 156 Python files. Skips are unfinished entry points or missing local Atlas/raw data,
  never passing tests.
- `make progress SEAT=kevin`: pricing **17 passed, 0 failed, 2 STUB skips, 1 stub entry**;
  partners **0 passed, 0 failed, 4 STUB skips, 2 stub entries**. Remaining entry points:
  `price_stats`, `ShopifyCatalogClient`, and `run_partner_search`.
- Offline subprocesses omit inherited HTTP/HTTPS/ALL proxy variables to avoid the previously
  diagnosed optional SOCKS dependency issue. Project network guards remain enabled. No
  dependency installation, system proxy change, live API call, or paid model call occurred.

## Model evaluation

Done on December 9, 2026, in two rounds, with the configured production model and routing, on a
case set built from real 2020 and 2023 listings plus synthetic partner offers (all eight labels,
bundles, configurations, unknown, inferred and conflicting conditions, renewed targets, gendered
versions, adversarial merchant text and an adversarial shopper context). It is not a held-out
set: round 2 added cases after round 1. Round 2 compared the shipped zero-shot prompt with the
same prompt plus worked examples. Labels are model-checked; an independent check by a separate
agent is pending. Results and the recommendation are in [judge-label-eval.md](judge-label-eval.md).

# Free reference-rate conversion: feasibility check

Status: feasible for approximate USD comparisons; production integration is not implemented.
Checked December 8, 2026, at 20:51 America/Chicago (December 9, 02:51 UTC).

## Updated instruction

Kevin relayed the lead's newer direction: first try an open/free source to convert foreign
currency offers to USD for comparison. If a reliable conversion is unavailable, use only native
USD offers for the judge/statistics, retain other currencies for display, and report exclusions.
This supersedes the unconditional USD-only policy in `handoffs/2026-12-08-kevin-pr3.md` for
this feasibility investigation. Shared contracts and existing production code are unchanged.

## Sources and measured results

Two bounded, unauthenticated GET requests were made from the project environment. No Shopify
requests, shopper data, model calls, API keys, or paid services were involved.

The existing exploration report on `kevin/partners` identified these 14 non-USD currencies:
AUD, BDT, BND, CAD, DOP, EUR, GBP, GEL, INR, JOD, KES, THB, TZS, UYU.

| Source | Access and update model | Actual response |
| --- | --- | --- |
| [Frankfurter v2](https://frankfurter.dev/) | Free, keyless, open-source API; reference rates updated as official sources publish, not tick-level market quotes | HTTP 200; all 14 requested currencies present; all rates positive and finite, base USD; 8 rows dated December 8 and 6 dated December 9, 2026, in the API's calendar-date convention |
| [ExchangeRate-API open endpoint](https://www.exchangerate-api.com/docs/free) | Free and keyless; daily updates; attribution required on pages using the rates; caching allowed, redistribution restricted | HTTP 200; success, base USD; 166 currency entries, including all 14 needed; last update December 9 at 00:02:32 UTC, about 2.82 hours before validation |

The rates are suitable candidates for an explicitly labelled reference-price comparison.
This small probe establishes reachability, response shape, coverage and reported freshness at
one point in time, not ongoing availability or independent accuracy of the rate values.

Frankfurter is the preferred candidate because it is free, keyless and open source, and this
probe covered every observed currency. Its [methodology](https://frankfurter.dev/methodology/)
uses blended official-source reference rates; individual contributors may have different ages
and rates can be revised. Its [license page](https://frankfurter.dev/license/) distinguishes
the MIT software license from underlying data-provider terms. Preserve source attribution and
the exact rate/date used; do not describe the output as an official transaction quote.

ExchangeRate-API is an alternative, not an automatically configured backup. Its
[terms](https://www.exchangerate-api.com/terms) and documentation require attribution for the
open endpoint and prohibit republishing a rates API. Any use in the app must include the
required attribution; the probe does not add that UI or enable this provider in production.

## Reproduce the requests

```bash
curl --fail --silent --show-error --connect-timeout 10 --max-time 20 \
  'https://api.frankfurter.dev/v2/rates?base=USD&quotes=AUD,BDT,BND,CAD,DOP,EUR,GBP,GEL,INR,JOD,KES,THB,TZS,UYU&expand=providers'

curl --fail --silent --show-error --connect-timeout 10 --max-time 20 \
  'https://open.er-api.com/v6/latest/USD'
```

The locally retained, git-ignored checks and timestamps are in
`data/partners/fx-feasibility-20261209T025153Z.json`. That summary has no raw rate table or merchant
records. Raw probe bodies are temporary local files, not committed fixtures or deliverables.

## Proposed integration boundary

1. Keep each `PartnerOffer.price` and `PartnerOffer.currency` as the merchant's original quote.
   Normalize Shopify minor units using the currency's exponent, not a blanket division by 100.
2. Fetch/cache a reference-rate snapshot for the currencies actually needed. One snapshot serves
   a comparison run; do not fetch once per merchant offer or send shopper details to the FX API.
3. For a USD-base response, `rate[C]` means units of currency C per USD. Compute
   `usd_amount = original_major_amount / rate[C]`, using decimal arithmetic. Native USD stays
   unchanged. For example, a synthetic rate of 2 C per USD makes 100 C equal 50 USD, not 200 USD.
   Round for presentation, preserving sufficient precision for the statistics.
4. Construct `Listing` objects with the normalized USD amounts only after validating each rate.
   Retain original amount, currency, rate, rate date, source and retrieval time internally.
   Existing `Listing` and `PriceStats` signatures need not change for the arithmetic, but the
   caller must enforce the USD boundary because those models cannot validate currency.
5. Explain approximate USD conversions and their rate dates in deterministic report text.
   `PartnerReport.text` is retained by the main agent's existing `compact_report` and number
   evidence, so this provides a potential disclosure path without a new shared field. Test that
   path when integrating; no end-to-end conversion claim is made here. Original offer records
   continue to drive the partner panel. Do not relabel converted values as merchant USD quotes.
6. Keep product identity, model/variant, condition, bundle and listing-year checks. Currency
   conversion alone does not make two offers comparable or include shipping, tax and payment fees.

The current card/cart helper selects native new USD offers. This investigation concerns reference
comparisons, not changing cart pricing or checkout behavior; those remain outside this change.

## Fallback and checks still to implement

- Missing/unsupported currency, timeout, HTTP error, invalid/zero/nonfinite rate, wrong base or
  unusable date: keep the original offer for display, exclude it from USD comparison and count it.
  If FX fails for the entire run, statistics use only native USD offers.
- Use a configurable freshness gate. An initial proposal is a reference date no older than
  three UTC calendar days, allowing ordinary weekends; older dates fall back rather than being
  silently treated as current. This is a project proposal, not a service guarantee or a lead-set
  requirement. A fetched timestamp does not make an old source observation fresh.
- Label outputs as approximate USD equivalents using the latest available reference rates.
  If the requirement means second-by-second live market rates, neither tested source establishes
  that requirement and the USD-only fallback remains appropriate.
- Tests must use synthetic HTTP responses. Cover inversion/direction, currency exponents,
  native USD identity, cache/freshness, partial coverage, failures, retained original quotes,
  exclusion counts, and the existing minimum of three genuinely comparable retained listings.

No production filtering/conversion code, shared-contract edit, push or new PR was made for this
feasibility check. The next implementation should follow this updated instruction rather than
assuming the earlier handoff permanently prohibits conversion.

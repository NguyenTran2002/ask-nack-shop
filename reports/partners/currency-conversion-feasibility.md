# Free reference-rate conversion: feasibility check

Status: Frankfurter conversion is implemented and wired into the partner comparison loop.
All five Kevin entry points are implemented and checked offline; see
[store-price-stats.md](store-price-stats.md) for current validation and remaining live checks.
The original feasibility probe was checked December 8, 2026, at 20:51 America/Chicago
(December 9, 02:51 UTC). The results below describe that probe, not new live calls.

## Updated instruction

Kevin relayed the lead's newer direction: first try an open/free source to convert foreign
currency offers to USD for comparison. If a reliable conversion is unavailable, use only native
USD offers for the judge/statistics, retain other currencies for display, and report exclusions.
Kevin then explicitly selected Frankfurter and requested the conversion component. These session
instructions supersede the unconditional USD-only policy in `handoffs/2026-12-08-kevin-pr3.md`.
Shared contracts and existing entry-point signatures remain unchanged.

## Implemented component and usage

- `src/nackshop/partners/fx.py`: `FrankfurterClient`, immutable rate provenance and snapshot views.
- `src/nackshop/partners/pricing.py`: `prepare_partner_listings`, normalized Listings, original
  price/conversion provenance, exclusions and deterministic report disclosure.
- `tests/unit/partners/test_fx.py`: 42 synthetic HTTP/cache/validation cases.
- `tests/unit/partners/test_pricing.py`: 17 conversion, fallback, statistics and report cases.
- `src/nackshop/pricing/stats.py`: docstring updated to identify the USD adapter; arithmetic and
  public signature unchanged.

```python
from nackshop.partners.fx import FrankfurterClient
from nackshop.partners.pricing import prepare_partner_listings

fx = FrankfurterClient()  # Reuse the instance to reuse its in-memory cache.
prepared = prepare_partner_listings(products, fx)  # products: list[PartnerProduct]
candidates = prepared.listings  # All amounts are now USD; original products are unchanged.
fx_note = prepared.describe_fx()  # Preserve this disclosure in PartnerReport.text.
```

Pass these candidates through the comparables judge before computing statistics. Its 50-candidate
limit still applies; the subagent owns total run limits and target selection.
The adapter's counts refer to prepared/excluded offer records, before comparability checks and
deduplication, and must not be presented as the final `PriceStats.count`.

The client fetches one complete USD-base rate table rather than a query for each offer. This
avoids an unsupported currency invalidating an otherwise supported filtered request. A requested
currency missing from that table is excluded individually. It makes no request for USD-only or
empty input, sends no shopper data, and follows no redirects or automatic retries.

Defaults are configurable: a 1-hour success cache, a 60-second failure cache, a maximum reference
date age of 3 UTC calendar days, and an httpx timeout of 5 seconds per HTTP operation. Failed
refreshes never silently reuse expired successes. Cached rows are checked for age on every use;
future dates, duplicate rate rows, wrong bases, nonfinite or nonpositive rates are rejected.
Concurrent callers share the cache under a lock. The HTTP timeout is not a whole partner-run
deadline; the implemented subagent separately enforces the whole-run deadline.

`PartnerOffer.price` must already be in major currency units. The Shopify client owns
minor-unit normalization. JPY/JOD tests verify that the adapter does not divide a normalized
amount by 100 again; raw Shopify payload parsing is covered separately by the client's tests.
Conversion uses Decimal; the shared Listing stores its existing float field. Values that cannot
be represented as a positive finite float are excluded, and intermediate prices are not rounded
to cents before statistics. Original amounts, currencies, rates, rate dates, retrieval times and
source URLs remain available in the returned entries. Passing `fx=None` explicitly selects
native-USD-only mode.

Local listing IDs are deterministic hashes of product ID, merchant, URL, currency and condition.
They are not Shopify lookup IDs. Identical records keep the same ID and cannot inflate the
existing statistics; conflicting prices for one identity trigger its existing refusal. This is
not entity resolution across different URLs or product groups.

Historical validation at the conversion-component milestone: `make lint test` passed
(1301 passed, 78 skipped, 0 failed). The 59 new tests use only
synthetic MockTransport responses, including the connection from converted Listings to the real
statistics function and from FX disclosure to the real main-agent report serializer. The usual
offline test subprocess removes inherited proxy variables to avoid the environment's optional
SOCKS dependency issue; project network guards remain enabled. No dependencies were added and
no live API/model request was made while implementing or testing the component.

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

## Integration boundary

1. Keep each `PartnerOffer.price` and `PartnerOffer.currency` as the merchant's original quote.
   Normalize Shopify minor units using the currency's exponent, not a blanket division by 100.
2. Fetch/cache one USD-base reference-rate table and select the currencies actually needed.
   One snapshot serves a comparison run; do not fetch once per merchant offer or send shopper
   details to the FX API.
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
   evidence; synthetic integration tests now verify that this disclosure survives the existing
   serializer. The implemented subagent appends it to comparison reports. Original offer records
   continue to drive the partner panel. Do not relabel converted values as merchant USD quotes.
6. Keep product identity, model/variant, condition, bundle and listing-year checks. Currency
   conversion alone does not make two offers comparable or include shipping, tax and payment fees.

The current card/cart helper selects native new USD offers. This investigation concerns reference
comparisons, not changing cart pricing or checkout behavior; those remain outside this change.

## Fallback behavior and integration status

- Missing/unsupported currency, timeout, HTTP error, invalid/zero/nonfinite rate, wrong base or
  unusable date: keep the original offer for display, exclude it from USD comparison and count it.
  If FX fails for the entire run, statistics use only native USD offers.
- The configurable freshness gate defaults to a reference date no older than three UTC calendar
  days, allowing ordinary weekends; older dates fall back rather than being silently treated as
  current. This is an implementation default, not a service guarantee or a lead-set requirement.
  A fetched timestamp does not make an old source observation fresh.
- Label outputs as approximate USD equivalents using the latest available reference rates.
  If the requirement means second-by-second live market rates, neither tested source establishes
  that requirement and the USD-only fallback remains appropriate.
- Tests use synthetic HTTP responses and cover direction, normalized JPY/JOD major units,
  native USD identity, cache/freshness, partial coverage, failures, retained original quotes,
  exclusion counts, and the existing minimum of three comparable retained listings. Raw Shopify
  minor-unit parsing and judge/subagent integration have their own synthetic unit checks.

The conversion component and partner-loop integration are complete offline. The loop calls the
adapter, judges the resulting candidates and preserves the deterministic disclosure in its
report. Real-model evaluation is deferred for this implementation submission, and a hosted
agent profile is still required for a production catalog smoke test. The earlier reference-rate
probe does not establish current service availability or live end-to-end comparison quality.
The exploration deliverables remain on `kevin/partners` / PR #3, not this independent branch.
Shared contracts remain unchanged.

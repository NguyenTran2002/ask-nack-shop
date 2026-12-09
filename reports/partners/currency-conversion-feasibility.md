# Reference-rate conversion for partner price comparisons

Status (December 9, 2026): conversion is decided (F37), implemented and wired into the partner
comparison loop, with the follow-ups of `b64746e`. A live check of the production fetch on
December 9 returned every currency we need (below). The original feasibility probe of December 8
is kept further down as history. Current validation for the whole seat is in
[store-price-stats.md](store-price-stats.md) and [judge-label-eval.md](judge-label-eval.md).

## The decision (F37)

On December 9 the lead chose currency conversion over USD-only statistics (decision F37 in
`ARCHITECTURE.md`). It amends the published handoff `handoffs/2026-12-08-kevin-pr3.md`, which had
said other-currency offers are "never converted". What F37 guarantees:

- **The merchant's own price comes first, everywhere.** A converted figure is never stated on its
  own, only after the merchant's quote and as an approximation:
  `EUR 30.00 (≈USD 33.33 at the Frankfurter reference rate of 2026-12-08)`.
- **Code writes every converted figure with the mark `≈USD`** (`fx.approx_usd`, to the cent, half
  up). The agent's number checks take marked figures out of the exact evidence
  (`fx.split_approximate`) and accept one in an answer only when an approximation word or sign
  directly precedes it ("about $33.33", "≈ USD 33.33", "~$33"; also "approximately", "approx.",
  "roughly", "around"), matched at its written precision.
- **A statistic over any converted offer opens with "Approximate USD comparison"** and says how
  many of its offers were converted, with the rate dates. Converted offers may count toward the
  three-comparable minimum because the line says so; excluded offers keep their explicit count.
- **Credited as "Frankfurter reference rates"**, never as one central bank: Frankfurter v2's
  default feed blends rates from many central banks and official sources. An ECB-only feed would
  drop 8 of the 14 non-USD currencies seen in the Shopify exploration.
- **No rate values or retrieval timestamps in report text**: their digits would vouch for
  unrelated figures in the main agent's number checks. The prepared entries keep them.
- Partner records and the UI keep native currencies; the cart still prices a partner product at
  its lowest new USD offer.

## Implemented component

- `src/nackshop/partners/fx.py`: `FrankfurterClient` (one USD-base table, cached), `FxRate`,
  `FxSnapshot`, and the `≈USD` helpers `approx_usd` and `split_approximate`.
- `src/nackshop/partners/pricing.py`: `prepare_partner_listings` (USD `Listing`s for the judge
  and statistics, original quotes kept, exclusions counted), `merchant_price`, `converted_note`
  and the deterministic disclosure `describe_fx`.
- `src/nackshop/partners/reporting.py`: the code-written statistic lines and retained-offer
  lines of a partner report.
- Tests (synthetic `MockTransport` bodies only): `tests/unit/partners/test_fx.py` (48 cases) and
  `tests/unit/partners/test_pricing.py` (21 cases).

```python
from nackshop.partners.fx import FrankfurterClient
from nackshop.partners.pricing import prepare_partner_listings

fx = FrankfurterClient()  # reuse one instance: it holds the day's table
prepared = prepare_partner_listings(products, fx)  # products: list[PartnerProduct]
candidates = prepared.listings  # USD amounts; the original products are unchanged
fx_note = prepared.describe_fx()  # deterministic disclosure for PartnerReport.text
```

The adapter's counts refer to prepared and excluded offer records, before comparability checks
and deduplication; they are never the final `PriceStats.count`. `fx=None` selects native-USD-only
mode.

## Fetch, cache and failure behaviour (current defaults)

| Setting | Default | Why |
| --- | --- | --- |
| Request | one `GET https://api.frankfurter.dev/v2/rates?base=USD`, the full table | one unsupported currency can't fail a filtered request; no shopper data, key, redirect or retry |
| Time bound | 3 s over the whole request (DNS, connect, headers and body), a hard wait on a worker of its own; httpx also gets 3 s per operation | fits inside one tool call's 15 s (F33, F39) |
| Size cap | 512 KB body (`MAX_RESPONSE_BYTES`) | a full table is a few tens of KB |
| Success cache | per UTC day: a table serves the rest of its UTC day, at most 24 h (`cache_ttl_s` 86,400) | the rates are daily reference rates |
| Failure cache | 60 s | a failing service isn't hammered |
| Freshness gate | a rate dated more than 3 UTC calendar days back is refused (`stale_rate`); a future date too | allows weekends; an old observation never passes as current |
| Concurrency | one refresh at a time, outside the lock; other callers wait at most the timeout plus 1 s, then fail closed | no caller blocks on the network under the lock |

Expired data is cleared before a refresh, so a failed refresh never reuses old rates. Duplicate
rows, wrong bases, nonfinite or nonpositive rates and malformed dates are rejected per currency.
On any failure the comparison falls back to native USD offers and states how many offers were
excluded and why. Conversion uses `Decimal` (`usd = amount / units_per_usd`); the shared
`Listing` stores a float, unrounded, and code rounds only for display. `PartnerOffer.price` is
already in major units: the Shopify client normalizes minor units by the currency's exponent
(JPY none, JOD three), and the adapter never divides again.

Local listing IDs are deterministic hashes of product ID, merchant, URL, currency and condition,
not Shopify lookup IDs, so identical records can't inflate a statistic and conflicting prices for
one identity trigger its refusal. This is not entity resolution across URLs or product groups.

## Live check of the production fetch (December 9, 2026)

One call through the production `FrankfurterClient` at 08:42 UTC (02:42 Chicago), asking for the
14 non-USD currencies the exploration saw (AUD, BDT, BND, CAD, DOP, EUR, GBP, GEL, INR, JOD, KES,
THB, TZS, UYU): the full table arrived in 0.14 s with 189 currencies; all 14 came back valid,
every one dated 2026-12-09, none unavailable; a second request in the same process was served
from the cache with no network call. This confirms the v2 endpoint shape the rewritten `fx.py`
expects (review Minor 16). It is one observation, not a statement about availability over time.
No rate values are recorded here.

## History: the feasibility probe of December 8

Two bounded, unauthenticated GET requests on December 8, 2026, at 20:51 Chicago (December 9,
02:51 UTC). No Shopify requests, shopper data, model calls, API keys or paid services.

| Source | Access and update model | Actual response |
| --- | --- | --- |
| [Frankfurter v2](https://frankfurter.dev/) | Free, keyless, open-source API; reference rates updated as official sources publish, not tick-level market quotes | HTTP 200; all 14 requested currencies present; all rates positive and finite, base USD; 8 rows dated December 8 and 6 dated December 9, 2026, in the API's calendar-date convention |
| [ExchangeRate-API open endpoint](https://www.exchangerate-api.com/docs/free) | Free and keyless; daily updates; attribution required on pages using the rates; caching allowed, redistribution restricted | HTTP 200; success, base USD; 166 currency entries, including all 14 needed; last update December 9 at 00:02:32 UTC, about 2.82 hours before validation |

Frankfurter was preferred: free, keyless, open source, and it covered every observed currency.
Its [methodology](https://frankfurter.dev/methodology/) blends official-source reference rates
whose contributors may have different ages, and rates can be revised; its
[license page](https://frankfurter.dev/license/) separates the MIT software license from the data
providers' terms. So the app credits the source and the rate date, and never presents a figure as
a transaction quote. ExchangeRate-API stays an unused alternative: its
[terms](https://www.exchangerate-api.com/terms) require attribution and forbid republishing a
rates API.

```bash
curl --fail --silent --show-error --connect-timeout 10 --max-time 20 \
  'https://api.frankfurter.dev/v2/rates?base=USD&quotes=AUD,BDT,BND,CAD,DOP,EUR,GBP,GEL,INR,JOD,KES,THB,TZS,UYU&expand=providers'
```

The probe's local, git-ignored summary (no raw rate table, no merchant records) is
`data/partners/fx-feasibility-20261209T025153Z.json`.

## Boundaries that still hold

1. Each `PartnerOffer.price` and `currency` stays the merchant's original quote.
2. One table per UTC day serves every comparison; never one request per offer; never shopper
   details to the FX API.
3. A USD-base rate means units of currency C per USD, so `usd = original / rate[C]` (a synthetic
   rate of 2 C per USD makes 100 C equal 50 USD, not 200).
4. Conversion alone never makes two offers comparable: identity, model, variant, condition,
   bundle and listing-year checks still apply, and shipping, tax and payment fees are not added.
5. A converted figure is a reference comparison, never a checkout price or a merchant's USD price.
   If second-by-second market rates were ever required, neither tested source provides them and
   the USD-only fallback is the answer.

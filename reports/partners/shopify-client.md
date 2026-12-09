# Shopify catalog client and normalized partner records

The existing `ShopifyCatalogClient` now implements `PartnerCatalog.search` and `get` using
Shopify's catalog MCP endpoint. Public names, signatures, and shared contracts are unchanged.
The client and its adapters are implemented and tested offline. The initial shared-test
blocker was fixed by the lead in `1511509` and merged into this branch in `e7bfc17`.
The post-sync baseline passes: 1452 passed, 73 skipped, 0 failed (see below).

## Request behavior

- Each nonempty `search` or `get` makes one `tools/call` request with the configured
  `meta.ucp-agent.profile`. No API key, automatic pagination, detail fan-out, redirect,
  retry, checkout operation, or persistent result cache is added. `limit=0` makes no call;
  otherwise a search accepts 1 to 50 results. The subagent must budget each explicit call.
- The profile must be an HTTPS URL. Shopify's example profile is rejected by this production
  client; the lead's hosted profile is still required for a real run. Construction is lazy
  and makes no request. Injected HTTP clients remain caller-owned; an internally created
  client is closed after its request.
- Text, image-only, and combined search are supported. Images are decoded locally, bounded
  to 5 MiB and 16 million pixels, oriented and resized to at most 1024 pixels, and encoded as
  JPEG without EXIF/GPS metadata. No image URL is fetched. No buyer IP/address/location
  fields are added to a request; the caller must supply a product-only query.
- The HTTP timeout is 5 seconds for connection and 10 seconds for each other HTTP operation,
  not a whole-run deadline. Response content is capped at 8 MiB. The future subagent remains
  responsible for its own elapsed-time, step, and catalog-call limits.
- JSON-RPC IDs, MCP errors, structured content, and UCP status are checked. HTTP/protocol
  failures raise `CatalogError`; they are not presented as successful empty searches. Empty
  searches return `[]`, and a missing/unusable detail returns `None`. Raw error messages and
  merchant payloads are not copied into the exception's public message.

## Normalization and comparison boundaries

| Source evidence | Existing shared representation |
| --- | --- |
| Product ID/title | `partner_id`/`title`; IDs over 200 characters are omitted, never truncated |
| Product image, then a retained variant image | Optional `image_url`; only valid HTTP(S) image links |
| Variant seller name and product URL | `PartnerOffer.merchant`/`url`, retaining attribution parameters |
| Integer minor amount and currency | Original-currency major-unit `price` and explicit `currency` |
| Exactly `["new"]` / `["secondhand"]` | `condition="new"` / `"used"`; other or missing evidence is `"unknown"` |
| Shopify-inferred condition/options | `inferred_fields` plus prefixed attribute keys |
| Any retained external offer | Product `source="external"`; per-offer sources also retained in attributes |

The currency exponent table contains the 165 current codes with numeric minor units in SIX's
ISO 4217 List One, publication **2026-09-17**. The implementation was compared with the official
XML on December 8, 2026 (Chicago), with an exact match. Examples: JPY divides by 1, USD by 100,
JOD by 1000, and CLF by 10000. Unknown codes and N.A. units are not assumed to be cents.
Missing/invalid prices are not replaced by list prices or product-level ranges. Unavailable
offers, missing seller names, and unusable links are omitted. Retained products record counts
of omitted and exact-duplicate offers in attributes; products with no usable offer are omitted.

`price_max` has no currency parameter in the shared signature, so this client interprets it
as a USD major-unit ceiling. The server filter is advisory: each returned offer is rechecked,
and only native USD amounts at or below that ceiling pass. **For an FX-aware budget, search
without `price_max`, then convert and filter in the caller.** Unfiltered search/detail preserve
supported foreign currencies unchanged. The client does not call Frankfurter or convert an
original offer to USD. No color filter is sent; color belongs in the query text.

Universal grouping is not proof of identical purchasable configurations. The existing
`attributes: dict[str, str]` keeps `offer:<index>:title`, `offer:<index>:source`, and
`inferred:offer:<index>:<option name>` for the returned offer order. Only selected variant
labels are used; product-level lists of available colors/sizes are not selected evidence.
No shared model field was added. `prepare_partner_listings` copies this evidence into the
existing `Listing.title` and retains an inferred-condition qualifier in `condition_hint`.
These keys are an internal convention within Kevin's modules; other implementations without
the keys retain their existing title behavior. Consumers must preserve offer order together
with these indexed attributes, or rebuild the attributes when reordering offers.

Different product groups are never merged by title. Exact normalized repeats are collapsed;
conflicting duplicate product IDs are omitted. Conflicting offer evidence remains visible to
the judge/statistics layer. The client itself does not classify equivalence, relax the minimum
sample size, or mix condition/year groups. Its normalized records are compatible with the
existing report serializer; real-model classification quality is a separate pending evaluation.

## Validation

Initial validation against local `origin/main` **eb81459**, December 8, 2026 (Chicago). An attempted
`git fetch origin` could not authenticate in the agent environment, so no newer remote state
or merge is claimed.

- 96 new synthetic tests in `tests/unit/partners/test_client.py` pass. They cover request
  budgets/envelopes, image metadata removal, money/condition/source mapping, invalid offers,
  duplicate IDs, advisory price filters, failures, report/Listing integration, and both real
  and stubbed catalog behavior in the existing service builder.
- Two existing FX-adapter assertions now expect the preserved inferred-condition qualifier.
  The underlying new/used/unknown rules and FX arithmetic are unchanged.
- Owned pricing/partner unit tests plus pricing acceptance: **240 passed, 2 STUB skips**.
- Ruff check/format: **passed**, 158 Python files. Full `make lint test`:
  **1451 passed, 73 skipped, 1 failed** in 10.22 seconds. The sole failure is below.
- `make progress SEAT=kevin`: pricing **17 passed, 0 failed, 2 STUB skips, 1 stub**;
  partners **0 passed, 0 failed, 4 STUB skips, 1 stub**. Remaining entry points are
  `price_stats` and `run_partner_search`. The client has no separate shared acceptance test;
  its unit checks do not count as completed subagent acceptance tests.
- Tests use synthetic values and `httpx.MockTransport`, with project network guards enabled.
  Only offline test subprocesses omit inherited proxy variables for the previously documented
  optional SOCKS issue. No shared file, dependency, global proxy setting, or fixture was changed.
  No live catalog, FX, or paid model request was made. Official documentation and the public
  ISO currency table were retrieved for implementation verification.

## Resolved note for the lead: the shared stub test

`tests/unit/agent/test_services.py::test_a_stub_catalog_class_is_never_built` calls
`build_services` with a profile URL and previously asserted `partner_catalog is None` without
replacing the production class with a stub. Once Kevin implemented the class and removed
`@stub`, `build_services` correctly creates it, as the neighboring integration test and the
handoff require. This makes the old unconditional assertion fail.

The lead's commit **1511509** now explicitly monkeypatches
`services_module.ShopifyCatalogClient` to a local class decorated with the existing `stub`
helper. It preserves the test's purpose after the production client is implemented.

Kevin fetched the update in his Terminal; merge **e7bfc17** brought it into `kevin/pricing`
without conflicts. Before restoring the in-progress subagent, `uv sync --offline --locked`
and `make lint test` passed: **1452 passed, 73 skipped, 0 failed**, 158 formatted Python files.
The historical failing result above is retained for provenance. No shared file was edited
locally, no assertion was skipped, and no production stub marker was restored to hide it.
Current subagent validation is in [partner-subagent.md](partner-subagent.md).

## Remaining integration

`run_partner_search` is now implemented and covered separately in
[partner-subagent.md](partner-subagent.md). The store `price_stats` wrapper is also implemented;
see [store-price-stats.md](store-price-stats.md) for current seat progress. Finish the separate
model evaluations. A real
catalog smoke test requires the hosted agent profile; none was run against an exploration
profile as a substitute. Source/configuration evidence and errors are tested offline, not
claimed as live end-to-end validation.

## References

- [Shopify Global Catalog MCP](https://shopify.dev/docs/agents/catalog/global-catalog)
- [Global Catalog extension](https://shopify.dev/docs/agents/catalog/global-catalog-extension)
- [Catalog usage guidelines](https://shopify.dev/docs/agents/catalog)
- [SIX ISO 4217 maintenance](https://www.six-group.com/en/products-services/financial-information/market-reference-data/data-standards.html)
- [SIX List One XML](https://www.six-group.com/dam/download/financial-information/data-center/iso-currrency/lists/list-one.xml)
- Existing exploration branch: `reports/partners/shopify-field-schema.md` (field shapes only).

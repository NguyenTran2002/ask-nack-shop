# OpenRouter providers for `qwen/qwen4-35b-a3b` (main agent)

Measured 2026-12-08, about 14:00 to 14:45 Central. Raw data: `openrouter-providers-2026-12-08.json`.
Total spend about $0.054 (`usage.cost`).

## Method

- Endpoints listed from `/api/v1/models/qwen/qwen4-35b-a3b/endpoints`. ZDR status from
  `/api/v1/endpoints/zdr` (the endpoint list itself does not show it). Routing options checked in the
  provider-routing docs.
- 13 endpoints exist. Not ZDR: Chutes (fp4) and Alibaba (quantization unknown). Fp4: Makora, Chutes.
  That leaves 8 ZDR, non-fp4 endpoints, all tested: Venice, AkashML, Io Net, Featherless,
  Morph, and three PrimeIntellect tiers (default fp8, `flex`, `fast`).
- Every request pinned with `provider: {order: [x], allow_fallbacks: false, zdr: true}`, not streamed,
  `temperature: 0`, `usage: {include: true}`. The model "thinks" by default: about half of the
  completion tokens in text answers are reasoning tokens (counted in tok/s below).
- 3 runs per endpoint, each run: (a) two tools (`search`, `facets`), "search for X and list the
  brands", `tool_choice: auto`; (b) the same with `required`; (c) a product photo (Italeri Volvo truck
  kit box, 32 KB JPEG, base64) plus "what is this"; (d) a plain answer of about 300 words (the model
  wrote 850 to 1,050 tokens, reasoning included); plus (e) a tool round trip: tool results fed back,
  `auto`, to check the second turn of the main loop.
- Later checks: `response_format` json_schema (2 runs each, the comparables-judge shape), and unpinned
  routing with the recommended settings.
- A first full run overlapped with a second copy of the script by mistake; both agreed in kind. The
  table is the clean third run. The overlapped run is kept in the JSON for comparison.

## What the code needs

- Main loop: `tool_choice: "auto"`, parallel calls, image input, no streaming.
- Nothing in `src/` sends `tool_choice: "required"` today. The two forced-output paths use
  `response_format` json_schema (the color pass already does, strict; the comparables judge and the
  partner report are "forced JSON"), not forced tool calls. A provider must support `response_format`
  for those, and `require_parameters: true` enforces it.

## Endpoints

Prices per million tokens (input / output). Latency is the median of 3 non-streamed requests, in
seconds. tok/s is the median for the plain answer (all generated tokens, reasoning included, divided
by total time).

| Endpoint | Quant | Price | Tools auto (2 parallel, valid args) | `required` | Image | auto | required | image | plain | tok/s | Failures |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| PrimeIntellect flex (`service_tier: flex`) | fp8 | $0.03 / $0.18 | 3/3 | 3/3, but 1 call instead of 2 | ok | 0.62 | 0.59 | 1.47 | 4.25 | 193 | none |
| AkashML | fp8 | $0.06 / $0.36 | 3/3 | 3/3, 2 calls | ok | 0.75 | 0.72 | 2.10 | 4.38 | 211 | none |
| Venice | fp8 | $0.04 / $0.30 | 3/3 | not supported (404 from router) | ok | 0.99 | none | 2.36 | 5.87 | 167 | one 429 (json_schema test) |
| PrimeIntellect (default) | fp8 | $0.06 / $0.36 | 3/3 | 3/3, 1 call | ok | 0.84 | 0.60 | 1.96 | 6.62 | 140 | none |
| PrimeIntellect fast (`priority`) | fp8 | $0.12 / $0.72 | 3/3 | 3/3, 1 call | ok | 0.89 | 0.78 | 2.59 | 6.97 | 127 | none |
| Io Net | fp8 | $0.06 / $0.36 | 3/3 | 3/3, 2 calls | ok | 2.78 | 1.43 | 3.53 | 16.13 | 60 | none; empty json_schema output |
| Morph | fp8 | $0.06 / $0.36 | 3/3 | not supported (404) | ok | 2.39 | none | 9.13 | 20.15 | 45 | no `response_format` |
| Featherless | bf16 | $0.06 / $0.36 | 3/3 | 3/3, 2 calls | ok | 2.40 | 2.78 | 7.20 | 22.29 | 38 | 429 in the earlier run; no `response_format` |

Notes:

- Every tool-call argument set parsed as JSON and matched the schema (required keys, types, enum) in
  every run that returned calls. The tool round trip (turn two) worked on all 8, medians 0.85 to 2.9 s.
- Image answers were all correct and alike: Italeri Volvo FH4 Globetrotter XL, 1:24, kit 3940, box
  features read correctly. A few misread "engine and frame" as "engine and brake" (Venice, AkashML,
  Morph, PrimeIntellect default and flex). Image input costs little (about 230 prompt tokens).
- Cost for the plain answer: flex $0.00016, Venice $0.00030, the $0.06/$0.36 group about $0.00033,
  fast $0.00065. Fast is twice the price and not faster than flex or AkashML today, so it is not worth it.
- Run to run, Io Net, Featherless and Morph swing a lot (Featherless plain 10 to 25 s) and are 2 to 5
  times slower than the top three. The listed 30-minute p50 throughput agrees (Io Net 102, Featherless 84,
  Morph 53, against Venice 176, PrimeIntellect fast 158, flex 129, AkashML 126 tok/s).
- Differences from December 7: Venice no longer clearly leads (AkashML and PrimeIntellect flex beat it
  here, non-streamed); Morph is up but slow; the `required` limits are confirmed (Venice and Morph lack it).
- `response_format` json_schema (strict): AkashML 2/2 valid, PrimeIntellect flex and fast valid, default
  fp8 1 of 2 valid, Venice 1 valid and 1 rate-limited (429), Io Net returned an empty list twice,
  Featherless and Morph have no support. The judge's label choices in my toy prompt were poor on every provider
  (it kept answering "accessory"): that is the untuned prompt, not a provider result.

## Routing facts learned

- Naming a tier in `order` (`primeintellect/flex`) opts into that tier. Setting `service_tier: "flex"`
  instead limits the whole request to flex endpoints (Venice and AkashML were skipped), so do not use
  `service_tier` with a fallback list.
- Without opting in, tier rows (flex, fast) are excluded from routing.
- With `require_parameters: true`, a `required` request skipped Venice and was served by AkashML; `auto`
  stayed on the first listed endpoint. Venice does not list `seed`, so sending `seed` would drop it too.
- `only` accepts the tag `primeintellect/flex` next to bare slugs.

## Recommendation

```json
{
  "provider": {
    "order": ["primeintellect/flex", "venice", "akashml"],
    "only": ["primeintellect/flex", "venice", "akashml"],
    "allow_fallbacks": true,
    "zdr": true,
    "quantizations": ["fp8", "bf16"],
    "require_parameters": true
  }
}
```

- **Order:** PrimeIntellect flex first (cheapest, fastest or near it, and clean on every parameter),
  Venice second (second cheapest, fast, tools `auto` only), AkashML third (fastest on text, full
  parameter support, but 20 to 100 percent dearer per token). If flex ever shows long waits (a slow answer
  does not trigger a fallback), swap AkashML to the front: it is the safest all-round endpoint.
- **`allow_fallbacks: true` with `only`:** a 429 or 5xx moves to the next one, and never spills to Io Net,
  Morph or Featherless, or a non-ZDR provider.
- **`quantizations: [fp8, bf16]`:** a guard that keeps fp4 (Makora, Chutes) and unknown (Alibaba) out.
  **`zdr: true`** on every request.
- **`require_parameters: true`:** keeps any call that sends `tool_choice: required` or
  `response_format` off endpoints that lack them (Venice for the first). It does not reduce the main
  loop, which only needs `auto`. Do not send `seed` unless Venice may be dropped.
- **Calls that must avoid a provider:** none today, since no code requires forced tool calls. If one is
  added, `require_parameters` already skips Venice. Io Net, Morph and Featherless stay out of every
  list (Io Net's empty json_schema output; Morph and Featherless have no `response_format`).
- **PrimeIntellect `required` returned one call where others returned two.** If a forced call must
  make parallel calls, prefer AkashML for that call.
- Do not use `primeintellect/fast`: double the price for no gain.
- Reasoning is on by default and makes up about 30 to 50 percent of output tokens (more on image
  and long answers). A `reasoning` setting could cut cost and time, but it is a quality decision I did
  not test.
- Sample size is small (3 runs, one afternoon, one prompt). Re-measure under real load before the demo.

# End-to-end answer eval (ARCHITECTURE.md Section 10)

The lead's part of Section 10: NACK's answers, run end to end through the real agent, judged by a
model and scored in code. It covers the course brief's "response relevance" and adds groundedness,
correctness against gold records and price exactness. Harness: `reports/agent/e2e_eval.py`.
Questions: `reports/agent/e2e-questions.jsonl`. Tests: `tests/unit/agent/test_e2e_eval.py`.

**Status (2026-12-09):** harness and question set built; one plumbing smoke on the fixture
catalogs and one re-judge after the review's fixes (below). The full run waits for the real 2020
index (and the 2023 index for the `extended-2023` questions) and for `build_services(ledger=...)`
from the F44 wiring (see "One turn per question").

## Method

### One turn per question

Each question is one chat turn through the public entry point, exactly as the API runs it:
`build_services(get_settings())` then `run_turn`, with no history, partners off (a fresh
`ConversationState`) and the shopper's photo when the question has one (normalized by
`load_photo_file`, as `make ask` does). The retriever is whatever `build_services` selects; the
harness never chooses it and records `retriever_kind` on every row.

- **The ledger:** `build_services` is called with `ledger=InMemoryLedger()`, so every component that
  records a call (the retriever's embedding client included) records it in memory and the live
  ledger on cluster A is never written. When `build_services` takes no `ledger` keyword (before the
  F44 wiring lands) and a Mongo URI is set, `run` refuses ("needs build_services(ledger=...) from
  the F44 wiring") before any call; with no Mongo URI, `build_services` keeps its ledger in memory
  anyway. The ledger is never swapped in after the build.
- **The tool outputs:** the chat client is wrapped (`AgentCapture`) to read each turn's tool
  outputs from the agent's own requests; the agent sees no difference. `run_turn`'s events carry
  only a summary and product IDs per tool result, so this leans on the loop sending every result
  back as a `tool` message; `sources_captured` on each row, and `score`, flag any turn where it
  didn't.
- **The cost:** the turn's metered client is passed to `run_turn` (its `llm` parameter, the same
  client it builds by default), so an errored turn still reports what it spent.

Per question the harness records: the answer as the shopper saw it (flagged figures included: masks before F51), the citations
with their cards' prices, any Partners-button suggestion, every tool call with its arguments, its
summary, its product IDs and the exact output the model read, the trace (model calls, repairs,
masks, dropped citations, gate refusals), the providers that served it, latency and cost.

### Question kinds

43 questions: 29 picked from the catalog records with a fixed seed (`SEED = "flow-e2e-v1"`, one
`random.Random` per kind) and 14 written by hand. Each carries its gold product IDs, a match rule
(`any`, `all` or `none`), what a good answer does, the gold facts and the gold records (typed fields
whole, long text cut), all fixed before any paid call.

| Kind | Count | Built from | What a good answer does |
| --- | --- | --- | --- |
| `facts_by_name` | 9 | 8 seeded, 1 hand | Finds a 2020 product by the name a shopper would type and answers from its record: price and age, dimensions and weight, model number and category, or main features (four templates, rotated). Hand: the Triple Eight helmet's colour and size variants |
| `find_by_description` | 6 | seeded | "Do you have any {category} for a {N}-year-old for ${budget} or less?" with no product named. The gold set is exactly what those words select under F23's rules: every project-catalog product with a category level of that name anywhere in its path (what some `category_prefix` filter ending there keeps; boys' and girls' costumes are both costumes), a listed age range holding the age, and `price.low` within the budget (1 to 8 products; any of them counts). A test recomputes each committed gold set from the question's own words. Picks skip a leaf under an "... Accessories" or "... Kits" level (doll "clothing & shoes", model-train "figures", craft-kit "jewelry" would mislead a shopper) and two records whose source data is wrong (`FIND_IMPLAUSIBLE`: a crystal kit listed for ages 8 months to 1 year, a snow kit filed under paint-by-number kits) |
| `comparison` | 6 | 5 seeded, 1 hand | Two store products from the same category: which costs less and by how much, or what differs. Hand: two K2 Alexis skates |
| `price_good` | 5 | 4 seeded, 1 hand | "Is $X a good price for ...?" on a product with at least three listings in the same product line (the title before its first comma: colours, sizes or characters, not always one model), so `price_stats` has candidates. The facts give where the price sits among those listings (computed from the records). Hand: the Triple Eight helmet in Zest, Small (the fixture comparables group) |
| `arithmetic` | 1 | hand | Two Celestron 44320 kits: the total via `calculate` |
| `not_carried` | 5 | hand | Products neither catalog has: Google Nest Mini, iPhone 15 Pro, PlayStation 5 console, Steam Deck, Peloton bike. The builder checks both catalogs (title-start patterns, so accessories "for" the product don't count) and fails if one appears. An unanchored search of both catalogs on 2026-12-09 found only accessories for each; the anchored check would miss a future title such as "Sony PlayStation®5 ...", which is fine for the pinned data |
| `extended_2023` | 7 | 5 hand, 2 seeded | Needs the 2023 index (`needs: extended-2023`). The brief's examples: none is in the 2020 data, and all but the Nest Mini are in the 2023 range: Galaxy S21 (only the S21 Ultra 5G), Echo Dot vs Nest Mini (five Echo Dot listings, a certified refurbished one included; Nest Mini in neither), AirPods Pro (two generations and a renewed pair), KitchenAid Artisan (KSM150PS), Fitbit Charge 4 (Special Edition). Seeded: a 2023 product's rating and price |
| `photo` | 4 | seeded | "What is this, and how much does it cost here?" with the product's own main photo from the local cache (`data/images/project/<id>.jpg`, `needs: photo`). An easy photo case by design: shopper photos from reviews are not downloaded |

`questions --check` rebuilds the set from the raw files and compares it byte for byte; `run`
refuses a file that differs (`--skip-check` overrides), so the gold always matches the catalog code
the index is built from. Examples never come from these questions (Section 7.6).

### The judge

One call per answer. The judge reads one JSON envelope: the question, whether a photo came with
it, the date the answer was written, the answer, the cited products, any Partners suggestion, the
sources (every tool call of the turn with the exact output the agent read, cut beyond 150,000
characters with a note) and the reference (expected behaviour, gold facts, gold records, products
not carried). It writes a reason before each verdict (the JSON schema fixes the key order) on three
criteria:

| Criterion | Verdicts | Meaning |
| --- | --- | --- |
| Relevance | pass / partial / fail | Answers every part of the question / some parts / none. "Can't be answered" passes only when the sources show the store truly can't (a tool refused or failed, the searches came back without it, the records lack the field); an unjustified "I couldn't find that" is partial beside other answered parts, fail otherwise |
| Groundedness | pass / fail | Every factual claim about a product, price, rating, count, availability or what the catalogs hold is supported by the sources (stated there, or following by a `calculate` result or an obvious comparison). "The store doesn't carry X" is supported when the turn's searches for X came back without it. How the store works (its two catalogs in general terms, the Partners button, the cart) and general advice are not claims; `[number not verified]` is not a claim. A claim that may rest on a source the judge was not shown (cut for size, or not captured) is not counted as unsupported, and the reason says so. Unsupported claims are listed. Judged only against the sources, never the judge's own knowledge |
| Correctness | correct / partial / incorrect | Agrees with the reference: right conclusion and every covered fact right / right conclusion, a fact asked for missing or a minor fact wrong / wrong conclusion or a wrong fact asked for |

**Not-carried questions:** saying plainly that the store doesn't carry the product, without
inventing what else the store holds, is relevant and correct; offering a real alternative that the
sources show, labelled with its catalog, is fine; claiming items or kinds of products the sources
don't show is a groundedness fail; presenting a different product or an accessory as the one asked
for is incorrect.

An answer passes when all three are at their best value. A judge call that fails or returns no
usable verdict is a judge failure, never a failed answer (`judge --only-failed` retries those).
The prompt is a zero-shot written procedure (Section 7.6: the evaluation judge is zero-shot). Every
verdict in this report is **model-judged**.

**Model:** `anthropic/claude-haiku-5.5` on OpenRouter, reasoning effort `max` (the setting of the
Ask NACK judge whose agreement check the choice rests on), `max_tokens` 64,000 (reasoning tokens
count against it and there is no fixed reserve for the verdict; a reply cut at `length` is a judge
failure), a 600 s timeout, forced JSON (`response_format` json_schema, strict), temperature left at
the default (Anthropic's reasoning needs it). Measured in the re-judge below: 9,000 to 16,500 output
tokens (mostly reasoning), 36 to 62 s and $0.005 to $0.009 per call, against about 1,000 tokens,
4 to 6 s and $0.001 at `high`, with the same verdicts on the three smoke answers.

- **Why not the agent's model:** the judge would grade its own answers, and claim-by-claim checking
  over long JSON tool outputs is beyond what a 3B-active model does reliably. Quality comes first.
- **Why Haiku 5.5:** a different model family from the answerer, and the same model the Ask NACK
  eval used as its judge, where a stronger model graded the judge blind and agreed on all 56 answers
  checked. Larger models cost 20 to 40 times more for a gain that check did not show; the `judge`
  command re-grades stored turns with any model for calibration (below).
- **Price and ZDR, checked 2026-12-09** on OpenRouter's `/api/v1/models` and
  `/api/v1/endpoints/zdr` (the method of `openrouter-providers.md`): two ZDR endpoints, Google
  Vertex (structured outputs) and Amazon Bedrock, both $0.10 input and $0.50 output per million
  tokens. For comparison: `anthropic/claude-sonnet-5.5` $2 / $10, `anthropic/claude-opus-5.5`
  $4 / $20 (both ZDR on the same two providers). The responses, filtered to these models and the
  agent's, are saved in `openrouter-judge-models-2026-12-09.json`.
- **Routing:** `zdr: true`, `data_collection: deny`, fallbacks on, `require_parameters: true` (the
  call carries `response_format`). No provider list or quantization filter: the agent's apply to
  its own model only (Anthropic endpoints report quantization "unknown", which the agent's filter
  excludes). If the judge model is set to the agent's model, it gets the agent's measured routing.
- Calls go through `MeteredChatClient` (ZDR enforced) into an in-memory ledger; cost is OpenRouter's
  reported `usage.cost`, with the list prices above as the fallback.

**Calibration (before results go in the report):** grade a sample of stored turns again with a
stronger judge, for example
`uv run python reports/agent/e2e_eval.py judge RESULTS.jsonl --judge-model anthropic/claude-sonnet-5.5`,
compare the verdicts, and check every disagreement by hand (Ask NACK's practice, D80 and D82).

### Code-scored metrics

| Metric | Definition |
| --- | --- |
| Gold cited | A gold product ID is among the answer's citations (all of them for `all`; none applies for `not_carried`) |
| Gold retrieved | A gold product ID is among the turn's tool results (search hits, records). Retrieved but not cited separates answer misses from retrieval misses |
| Price exact | Every money figure in the answer (found by the agent's own `number_claims`) traces to a gold record's price, a cited product's price, a `calculate` or `convert_units` result or a `price_stats` statistic (lowest, median, highest), or money the shopper wrote. A figure equal only to an uncited product's price (a possible misattribution) or to nothing fails it, and so does every figure the store's check masked (`[number not verified]`; the trace keeps each masked figure). Counted over answers that state or masked a money figure, so a fully masked answer counts as a fail |
| Gold price stated | For questions that ask for a price: the gold record's price (low or high, to the cent) appears in the answer (every gold product's for `all`). Not scored for `price_good`, whose question already states the price |
| Masks | Figures left flagged in the answer (figures the store's check could not verify): `[number not verified]` masks before F51, `<unverified>` flags since. The judge grades a flagged figure as a claim since F51, so groundedness and correctness from earlier runs don't pool with later ones |
| Latency, cost, tool calls | Per answer; cost is the turn's metered cost (the agent and any `price_stats` judge call); the judge's cost is reported apart |

Each row also keeps the price classes per figure, steps, repair rounds, gate refusals and whether
the Partners button was suggested. `score` recomputes the code metrics from the stored turns, so a
metric fix applies to old result files; `judge` re-grades against the current gold for each
question whose text is unchanged.

**Limit:** price exactness does not parse which product a sentence attributes a price to: a figure
equal to some cited product's price passes. The judge's correctness covers misattribution against
the gold record.

## How to run

From the repository root (an OpenRouter key in `.env`; the raw files for `questions`):

```bash
uv run python reports/agent/e2e_eval.py questions --check     # the file is still what the builder makes (free)
uv run python reports/agent/e2e_eval.py run --dry-run         # the plan, the retriever, photos found (free)
uv run python reports/agent/e2e_eval.py run                   # every question, then the judge
uv run python reports/agent/e2e_eval.py run --skip-needs extended-2023   # before the 2023 index exists
uv run python reports/agent/e2e_eval.py score reports/agent/e2e-results-<stamp>.jsonl
```

`run` writes `reports/agent/e2e-results-<UTC stamp>.jsonl`, one row per answer, and stops past
`--max-cost` (default $3). Other options: `--only IDS`, `--kinds KINDS`, `--repeats N`,
`--no-judge`, `--judge-model`, `--judge-effort`. `questions` rewrites the file (after a change to the
catalog cleaning, for instance) and refuses if any seeded kind comes out short.

**Expected cost and time of a full run:** in the smoke, about $0.0004 per agent turn; the judge at
`max` effort took $0.005 to $0.009 and 36 to 62 s per call on the small fixture outputs, so roughly
$0.3 to $0.5 and 30 to 45 minutes for the 43 questions on the real index (the agent's longer
records add input tokens). `--judge-effort high` cuts the judge to about a seventh of that.

**Few-shot vs zero-shot (Section 10):** the main agent answers zero-shot (F14). To compare a
few-shot variant once one exists behind a setting, run each arm with its own `--label` and pass both
files to `score`, which prints one table set per label. The harness never changes the prompt itself.

## Smoke on the fixture catalogs (2026-12-09; plumbing, not a result)

Three questions whose gold products are in the fixture catalog (`h-helmet-price`,
`h-celestron-two`, `absent-ps5`), retriever `fixture`, label `smoke-fixture`. The run cost $0.0039:
agent $0.0013 (served by PrimeIntellect), judge $0.0026 (Haiku 5.5 at `high`, served by Google
Vertex; 2,896 to 4,686 input tokens per call, 4 to 6 s). Every tool output was captured, every judge
reply parsed with each reason before its verdict, and the costs came from OpenRouter's reported
`usage.cost`.

After the review's fixes (the rubric on refusals, absence claims and not-carried questions, the
note on unseen sources, the `max` effort, the current gold), the same three stored turns were judged
again with `judge` (no new agent turns): $0.0207, file `e2e-results-20261209T094035Z-rejudged.jsonl`
(the first run's file was removed; its verdicts are below).

| Question | Before (`high`, first rubric) | After (`max`, revised rubric) |
| --- | --- | --- |
| `h-helmet-price` | relevance pass, groundedness fail, correctness partial; unsupported: "that's the best price you'll find" | relevance pass, groundedness fail, correctness partial; unsupported: the same claim |
| `h-celestron-two` | pass, pass, correct | pass, pass, correct (the unasked cart addition noted, not counted against it) |
| `absent-ps5` | relevance pass, groundedness fail, correctness correct; unsupported: "plenty of games and accessories for other systems", "no current Sony consoles to show you", "a 2023 listing of popular products from many departments" | relevance pass, groundedness fail, correctness correct; unsupported: "plenty of games and accessories for other systems" only (the absence claim is now supported by the empty searches, the catalog description is how the store works) |

The verdicts read as fair against the answers. Agent behaviour they surface: the price answer
quoted the `price_stats` figures correctly but made a market-wide claim and cited nothing; the
arithmetic answer was right ($89.10 from `calculate`) but put two kits in the simulated cart
unasked; the PlayStation answer was right that neither catalog has it but invented what else the
store holds.

## Results

Waiting for the real 2020 index. Verdicts are model-judged; `score` prints these tables.

### Judge verdicts (model-judged)

| Kind | Answered | Judged | Relevant | Partly relevant | Grounded | Correct | Partly correct | Incorrect | All three |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| facts_by_name | | | | | | | | | |
| find_by_description | | | | | | | | | |
| comparison | | | | | | | | | |
| price_good | | | | | | | | | |
| arithmetic | | | | | | | | | |
| not_carried | | | | | | | | | |
| extended_2023 | | | | | | | | | |
| photo | | | | | | | | | |
| all | | | | | | | | | |

### Code-scored

| Kind | Gold cited | Gold retrieved | Price exact | Gold price stated | Masks | Median latency (s) | Mean cost ($) | Mean tool calls |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| facts_by_name | | | | | | | | |
| find_by_description | | | | | | | | |
| comparison | | | | | | | | |
| price_good | | | | | | | | |
| arithmetic | | | | | | | | |
| not_carried | | | | | | | | |
| extended_2023 | | | | | | | | |
| photo | | | | | | | | |
| all | | | | | | | | |

### Calibration against a stronger judge

| Judge | Answers re-graded | Same verdict (all three) | Disagreements checked by hand |
| --- | --- | --- | --- |
| | | | |

## Headline run (December 9, 2026, about 10:30 AM; code e820285, both catalogs live)

All 43 questions on the real 2020 and 2023 indexes, after the prompt pass (`059bba1`) and the answer
checks (`e820285`); judge `anthropic/claude-haiku-5.5` at max effort, model-judged. Five turns first
failed on provider rate limits (HTTP 429, not a code fault) and were re-run; the merged file replaces
those rows: `e2e-results-20261209T163046Z-merged.jsonl` (raw: `...163046Z.jsonl`, re-runs: `e2e-results-20261209T172852Z.jsonl`).

| Kind | Relevant | Grounded | Correct | All three |
| --- | --- | --- | --- | --- |
| facts_by_name | 9/9 | 5/9 | 8/9 | 5/9 |
| find_by_description | 6/6 | 4/6 | 5/6 | 3/6 |
| comparison | 6/6 | 4/6 | 4/6 | 4/6 |
| price_good | 5/5 | 3/5 | 4/5 | 3/5 |
| arithmetic | 1/1 | 1/1 | 1/1 | 1/1 |
| not_carried | 5/5 | 4/5 | 5/5 | 4/5 |
| extended_2023 | 7/7 | 4/7 | 6/7 | 4/7 |
| photo | 4/4 | 1/4 | 2/4 | 1/4 |
| **all** | **43/43** | **26/43** | **35/43** | **25/43** |

Code-scored: gold product cited 37/38, price exact 42/43, gold price stated 16/16, median latency
6.7 s, about $0.0006 per answer. Against the baseline's 36 questions (2020 only, `121008Z`): all three
14/36 before, 21/36 now; grounded 18/36 before, 22/36 now; not-carried grounded 0/5 before, 4/5 now.
Groundedness remains the weak spot (small descriptive additions beyond the records); photo answers
are hard to ground because the judge cannot see the photo. Cost of the run: $0.50.

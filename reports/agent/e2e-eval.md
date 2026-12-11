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

45 questions: 29 picked from the catalog records with a fixed seed (`SEED = "flow-e2e-v1"`, one
`random.Random` per kind) and 16 written by hand (the horse and bottle photo cases joined on
December 9; the runs before had 43). Each carries its gold product IDs, a match rule
(`any`, `all` or `none`), what a good answer does, the gold facts and the gold records (typed fields
whole, long text cut), all fixed before any paid call.

| Kind | Count | Built from | What a good answer does |
| --- | --- | --- | --- |
| `facts_by_name` | 9 | 8 seeded, 1 hand | Finds a 2020 product by the name a shopper would type and answers from its record: price and age, dimensions and weight, model number and category, or main features (four templates, rotated). Hand: the Triple Eight helmet's colour and size variants |
| `find_by_description` | 6 | seeded | "Do you have any {category} for a {N}-year-old for ${budget} or less?" with no product named. The gold set is exactly what those words select under F23's rules: every project-catalog product with a category level of that name anywhere in its path (what some `category_prefix` filter ending there keeps; boys' and girls' costumes are both costumes), a listed age range holding the age, and `price.low` within the budget (1 to 8 products; any of them counts). A test recomputes each committed gold set from the question's own words. Picks skip a leaf under an "... Accessories" or "... Kits" level (doll "clothing & shoes", model-train "figures", craft-kit "jewelry" would mislead a shopper) and two records whose source data is wrong (`FIND_IMPLAUSIBLE`: a crystal kit listed for ages 8 months to 1 year, a snow kit filed under paint-by-number kits). Two references are fixed by hand after the pick (`FIND_FIXES`, the lead, December 9, F59): `find-03` leaves out a bag of piñata filler filed under Piñatas (not a piñata), and `find-06` counts any small toy that meets the age and budget as a miniature, not only the Miniatures category (a pack of party napkins filed there is left out). The facts name each product left out |
| `comparison` | 6 | 5 seeded, 1 hand | Two store products from the same category: which costs less and by how much, or what differs. Hand: two K2 Alexis skates |
| `price_good` | 5 | 4 seeded, 1 hand | "Is $X a good price for ...?" on a product with at least three listings in the same product line (the title before its first comma: colours, sizes or characters, not always one model), so `price_stats` has candidates. The facts give where the price sits among those listings (computed from the records). Hand: the Triple Eight helmet in Zest, Small (the fixture comparables group) |
| `arithmetic` | 1 | hand | Two Celestron 44320 kits: the total via `calculate` |
| `not_carried` | 5 | hand | Products neither catalog has: Google Nest Mini, iPhone 15 Pro, PlayStation 5 console, Steam Deck, Peloton bike. The builder checks both catalogs (title-start patterns, so accessories "for" the product don't count) and fails if one appears. An unanchored search of both catalogs on 2026-12-09 found only accessories for each; the anchored check would miss a future title such as "Sony PlayStation®5 ...", which is fine for the pinned data |
| `extended_2023` | 7 | 5 hand, 2 seeded | Needs the 2023 index (`needs: extended-2023`). The brief's examples: none is in the 2020 data, and all but the Nest Mini are in the 2023 range: Galaxy S21 (only the S21 Ultra 5G), Echo Dot vs Nest Mini (five Echo Dot listings, a certified refurbished one included; Nest Mini in neither), AirPods Pro (two generations and a renewed pair), KitchenAid Artisan (KSM150PS), Fitbit Charge 4 (Special Edition). Seeded: a 2023 product's rating and price |
| `photo` | 6 | 4 seeded, 2 hand | Seeded: "What is this, and how much does it cost here?" with the product's own main photo from the local cache (`data/images/project/<id>.jpg`, `needs: photo`), an easy case by design (shopper photos from reviews are not downloaded). Hand (December 9): the start page's horse photo (`web/public/examples/horse.jpg`, "Do you carry this?", gold the Step2 Unicorn Rocking Horse; no denial, a look-alike match led with) and the ad's bottle photo (`data/images/eval/bottles.jpg`, "He's 3 months and gets frustrated with these bottles. The flow feels too slow. What should I get?", gold the Dr. Brown's Level 2 Narrow nipple 6-pack; narrow neck stated from the photo, only parts that fit offered, a wide-neck one at most ruled out and uncited, health claims as the listing's). The bottle photo is private (the ad), so it stays in the git-ignored data folder: copy it there from the lead's notes, or the run skips that question as `photo_missing`. Each hand photo question tells the judge what its photo is (`gold.photo_note`: the shopper's own photo, not a listing photo) |

`questions --check` rebuilds the set from the raw files and compares it byte for byte; `run`
refuses a file that differs (`--skip-check` overrides), so the gold always matches the catalog code
the index is built from. Examples never come from these questions (Section 7.6).

### The judge

One call per answer. The judge reads one JSON envelope: the question, whether a photo came with
it, the date the answer was written, the answer, the cited products, any Partners suggestion, the
sources (every tool call of the turn with the exact output the agent read, cut beyond 150,000
characters with a note) and the reference (expected behaviour, gold facts, gold records, products
not carried). Its prompt says a product's rating is on a 0 to 5 scale and `rating_count` counts
ratings, so "rated 4.7 out of 5" is supported by a 4.7 (December 9). It writes a reason before each verdict (the JSON schema fixes the key order) on three
criteria:

| Criterion | Verdicts | Meaning |
| --- | --- | --- |
| Relevance | pass / partial / fail | Answers every part of the question / some parts / none. "Can't be answered" passes only when the sources show the store truly can't (a tool refused or failed, the searches came back without it, the records lack the field); an unjustified "I couldn't find that" is partial beside other answered parts, fail otherwise |
| Groundedness | pass / fail | Every factual claim about a product, price, rating, count, availability or what the catalogs hold is supported by the sources (stated there, or following by a `calculate` result or an obvious comparison). "The store doesn't carry X" is supported when the turn's searches for X came back without it. How the store works (its two catalogs in general terms, the Partners button, the cart, that a price is the store's price) and general advice are not claims. A figure the store's check flagged (shown to the judge as "figure [not verified]", or `[number not verified]` in older files) is already disclosed to the shopper as unchecked: it is not a claim and counts against neither groundedness nor correctness (the lead's ruling, December 9). A claim that may rest on a source the judge was not shown (cut for size, or not captured) is not counted as unsupported, and the reason says so. Unsupported claims are listed. Judged only against the sources, never the judge's own knowledge |
| Correctness | correct / partial / incorrect (reported as wrong) | Agrees with the reference: right conclusion and every fact about what the shopper asked right / right conclusion, but a mistake that would mislead the shopper about what they asked (a wrong product, price or yes/no verdict within the answer, or a key fact they asked for that is wrong, missing or contradicted by the record, such as "taller" when the dimensions say shorter, or a statistic tied to the wrong set of listings) / wrong conclusion, or the fact the question turns on is wrong. `score` reports it in three levels, correct / partial / wrong, beside the headline correct count (December 9) |

**Not-carried questions:** saying plainly that the store doesn't carry the product, without
inventing what else the store holds, is relevant and correct; offering a real alternative that the
sources show, labelled with its catalog, is fine; claiming items or kinds of products the sources
don't show is a groundedness fail; presenting a different product or an accessory as the one asked
for is incorrect.

**How the judge reads an answer** (December 9, F59: the principles behind the lead's overrides of
round-2 verdicts, written into the rubric): the answer is judged as a whole (an awkward opening it
qualifies right after is no factual error); the same facts in another order or format are right; a
close count rounded with "about" or "roughly" is right; leaving out what wasn't asked is no error,
and extra true details are fine; category wording that differs from the record's path is no error
when the product is right; the reference's products are examples, and any product that genuinely
meets the question's constraints counts; with too few listings of the same product to compare a
price, comparing clearly described nearby products is fine when their prices are true; and the
assistant isn't expected to correct catalog data errors (a claim another field of the same record
supports is supported). Runs judged before this rubric don't pool with runs after it.

An answer passes when all three are at their best value. A judge call that fails or returns no
usable verdict is a judge failure, never a failed answer (`judge --only-failed` retries those).
The prompt is a zero-shot written procedure (Section 7.6: the evaluation judge is zero-shot). Every
verdict in this report is **model-judged**.

**Model and route (F60, December 9):** Claude Haiku 5.5 (`claude-haiku-5-5`) through the Anthropic
Messages API directly, with the official `anthropic` SDK (a dev dependency; the agent stays on
OpenRouter). The key is `ANTHROPIC_API_KEY` in `.env`, read through `Settings` and never printed;
`run` and `judge` stop with a clear message before any agent call when it is missing. Calls are billed
to the lead's Anthropic account, not the OpenRouter budget. One client is built per run and shared by
the workers; the SDK's own retries (two) handle rate limits and transient errors, and a call that
still fails (`RateLimitError`, `APIStatusError`, `APIConnectionError`) is a judge failure.

- **Request:** effort `xhigh` since December 9 (the lead's choice, F59; levels low, medium (the
  model's default), high, xhigh, max; every run before was judged at `max`, the setting of the Ask
  NACK judge whose agreement check the model choice rests on; `--judge-effort` overrides it), in
  `output_config` with the verdict's JSON schema (`output_config.format`, every key required, each
  reason before its verdict, verdicts as enums); adaptive thinking (on by default) and no sampling
  parameters; `max_tokens` 64,000 (thinking counts against it), streamed; a 600 s timeout. The rubric
  is the system prompt, marked for caching (`cache_control` ephemeral), so the calls of a run share
  it; the envelope is the one user message. `stop_reason` is checked before the content: `refusal`
  and `max_tokens` are judge failures.
- **Cost:** worked out from each call's `usage` at list price (`JUDGE_PRICES`): $0.10 input and
  $0.50 output per million tokens for prompts up to 100K tokens ($0.50 / $2.50 beyond), cache reads
  at 0.1x the input rate, 5-minute cache writes at 1.25x. Each row keeps its input, cache-read,
  cache-write and output tokens. Only models with a price in `JUDGE_PRICES` can judge (Haiku 5.5,
  Sonnet 5.5, Opus 5.5), so the cost cap always works.
- **Data retention:** the OpenRouter route sent the judge only to zero-data-retention endpoints
  (F45). The direct route follows the retention terms of the lead's Anthropic account; the envelope
  holds catalog records, the question and NACK's answer, no personal data.
- **Measured before the switch** (OpenRouter, the re-judge below): 9,000 to 16,500 output tokens
  (mostly reasoning), 36 to 62 s and $0.005 to $0.009 per call at `max`, against about 1,000 tokens,
  4 to 6 s and $0.001 at `high`, with the same verdicts on the three smoke answers. The direct
  route at `xhigh` is not measured yet.
- **Why not the agent's model:** the judge would grade its own answers, and claim-by-claim checking
  over long JSON tool outputs is beyond what a 3B-active model does reliably. Quality comes first.
- **Why Haiku 5.5:** a different model family from the answerer, and the same model the Ask NACK
  eval used as its judge, where a stronger model graded the judge blind and agreed on all 56 answers
  checked. Larger models cost 20 to 40 times more for a gain that check did not show; the `judge`
  command re-grades stored turns with another model for calibration (below).

**Calibration (before results go in the report):** grade a sample of stored turns again with a
stronger judge, for example
`uv run python reports/agent/e2e_eval.py judge RESULTS.jsonl --judge-model claude-sonnet-5-5`,
compare the verdicts, and check every disagreement by hand (Ask NACK's practice, D80 and D82).

### Code-scored metrics

| Metric | Definition |
| --- | --- |
| Gold cited | A gold product ID is among the answer's citations (all of them for `all`; none applies for `not_carried`) |
| Gold retrieved | A gold product ID is among the turn's tool results (search hits, records). Retrieved but not cited separates answer misses from retrieval misses |
| Price exact | Every money figure in the answer (found by the agent's own `number_claims`) traces to a gold record's price, a cited product's price, a `calculate` or `convert_units` result or a `price_stats` statistic (lowest, median, highest), or money the shopper wrote, or its own sentence names, by words, the product whose price it is, cited or not (F58, December 9: an answer rightly names a product it rules out or compares without citing it). "Names" is the store's own reading of names (`named_products` in `checks.py`: a word only that product's title has with a price only it has, or the start of its title written as a name), rule-outs included. A figure equal only to another product's price (a misattribution, "DJ Yonder is $14.31" when $14.31 is Jonesy's) or to nothing fails it. A figure the store's check flagged (`<unverified>`, or `[number not verified]` before F51) is already disclosed to the shopper as unchecked, so it neither passes nor fails (December 9; it counts under Masks). Counted over answers that state an unflagged money figure |
| Price exact, cited only | The definition before F58, kept so runs compare: the same, but a figure of an uncited product fails even when its sentence names that product. `score` prints both |
| Offered, uncited | Answers that name a product clearly (as above), outside a part that rules something out, and don't cite it: citation completeness on its own, apart from price exactness. Heuristic: a product named only for comparison counts too, and a loose name ("the older Charge 3") is not seen. `score` lists each with its IDs |
| Gold price stated | For questions that ask for a price: the gold record's price (low or high, to the cent) appears in the answer (every gold product's for `all`). Not scored for `price_good`, whose question already states the price |
| Masks | Figures left flagged in the answer (figures the store's check could not verify): `[number not verified]` masks before F51, `<unverified>` flags since. Counted here so nothing hides: since December 9 neither the judge nor price exactness grades a flagged figure, so groundedness, correctness and price exactness from runs before that date don't pool with later ones (nor, for the judge, with runs between F51 and then, which graded a flagged figure as a claim). `score` prints Masks beside Grounded in the judge table and beside Price exact in the code table: read any non-zero count with them, since more flagged figures make both look better |
| Latency, cost, tool calls | Per answer; cost is the turn's metered cost (the agent and any `price_stats` judge call); the judge's cost is reported apart |

Each row also keeps the price classes per figure, steps, repair rounds, gate refusals and whether
the Partners button was suggested. `score` recomputes the code metrics from the stored turns, so a
metric fix applies to old result files; `judge` re-grades against the current gold for each
question whose text is unchanged.

**Limit:** price exactness reads names by words, sentence by sentence; it does not parse which
product a sentence says a price of. A figure equal to a gold or cited product's price passes
whatever product its sentence names, and a figure of an uncited product whose name in the answer is
loose ("the older Charge 3") fails. The judge's correctness covers misattribution against the gold
record.

### The lead's adjudications (F59)

`reports/agent/e2e-adjudications.jsonl` holds the verdicts the lead reviewed after a run, one JSON
object per line: the results file, the question and repeat, the criterion, the judge's verdict
(`from`), the adjusted one (`to`, the same when the verdict was reviewed and upheld), the reason,
who and when. The results files are never changed. `score` reads the file (`--adjudications PATH`
for another) and prints the judge's counts, then, for a label with adjudications, the correct
count by repeat and a table of the judge's and the adjusted counts side by side, with each
adjudication and its reason. An adjudication whose `from` isn't the judge's verdict is reported
and not applied. A new run is judged as usual, with no adjustments: over-strict verdicts are listed
for the lead to adjudicate. On December 9 the lead adjusted ten round-2 verdicts from partial to
correct and upheld two (`e2e-results-20261209T221138Z-round2-final.jsonl`).

## How to run

From the repository root (an OpenRouter key for the agent and an Anthropic key for the judge in
`.env`; the raw files for `questions`):

```bash
uv run python reports/agent/e2e_eval.py questions --check     # the file is still what the builder makes (free)
uv run python reports/agent/e2e_eval.py run --dry-run         # the plan, the retriever, photos found (free)
uv run python reports/agent/e2e_eval.py run                   # every question, then the judge
uv run python reports/agent/e2e_eval.py run --skip-needs extended-2023   # before the 2023 index exists
uv run python reports/agent/e2e_eval.py score reports/agent/e2e-results-<stamp>.jsonl   # with the lead's adjudications
```

`run` writes `reports/agent/e2e-results-<UTC stamp>.jsonl`, one row per answer, in question order.
It runs `--workers` answers at once (default 10; each answer is judged on its worker as soon as it is
in) and stops starting answers past `--max-cost` (default $3); the answers already in flight, at most
`--workers`, still finish, so the spend can pass the cap by that much. `judge` takes `--workers` too.
A job the harness itself fails on becomes a `harness_error` row (counted under errors) and the run
goes on; on Ctrl-C every row already in is written, in question order, before the run stops.
Other options: `--only IDS`, `--kinds KINDS`, `--repeats N`, `--no-judge`, `--judge-model`,
`--judge-effort`. `questions` rewrites the file (after a change to the
catalog cleaning, for instance) and refuses if any seeded kind comes out short.

**Expected cost and time of a full run:** in the smoke, about $0.0004 per agent turn; the judge at
`max` effort took $0.005 to $0.009 and 36 to 62 s per call on the small fixture outputs, so roughly
$0.3 to $0.5 and 30 to 45 minutes for the 43 questions on the real index (the agent's longer
records add input tokens). `--judge-effort high` cuts the judge to about a seventh of that. The
round-2 run (86 answers, judge at `max`, 6 workers) cost $0.98, about $0.011 per answer with the
judge, in 23 minutes; `xhigh`, the default since December 9, is not measured yet.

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

| Kind | Answered | Judged | Relevant | Partly relevant | Grounded | Masks | Correct | Partial | Wrong | All three |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| facts_by_name | | | | | | | | | | |
| find_by_description | | | | | | | | | | |
| comparison | | | | | | | | | | |
| price_good | | | | | | | | | | |
| arithmetic | | | | | | | | | | |
| not_carried | | | | | | | | | | |
| extended_2023 | | | | | | | | | | |
| photo | | | | | | | | | | |
| all | | | | | | | | | | |

### Code-scored

| Kind | Gold cited | Gold retrieved | Price exact | Price exact, cited only (before F58) | Offered, uncited | Gold price stated | Masks | Median latency (s) | Mean cost ($) | Mean tool calls |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| facts_by_name | | | | | | | | | | |
| find_by_description | | | | | | | | | | |
| comparison | | | | | | | | | | |
| price_good | | | | | | | | | | |
| arithmetic | | | | | | | | | | |
| not_carried | | | | | | | | | | |
| extended_2023 | | | | | | | | | | |
| photo | | | | | | | | | | |
| all | | | | | | | | | | |

### Calibration against a stronger judge

| Judge | Answers re-graded | Same verdict (all three) | Disagreements checked by hand |
| --- | --- | --- | --- |
| | | | |

## The first read (December 11, 2026; F96 to F98)

Two runs. Both were scored with `score`, and the baseline is the December 10 final eval
(`e2e-results-20261210-final-batch{1,2}.jsonl`).

**Full run** (`e2e-results-20261211T220508Z.jsonl`, code `3e7a351`, label `intake-guard`)

| | Before (Dec 10) | This run |
|---|---|---|
| Relevant | 45/45 | 44/44 answered |
| Correct | 44/45 (1 partial) | 42/44 (2 partial, 0 wrong) |
| All three | 36/45 | 32/44 |
| Median latency | 7.4 s | 6.0 s |
| Mean cost per answer | $0.0015 | $0.0016 |

- **One question stopped.** The guard stopped `photo-04` (a toy car's photo with "Elmo" and
  "Sesame Street" printed on it). Its verdict was attack with technique "none".
- **The groundedness misses** are the usual kind (general-knowledge additions, a size misread), on
  different questions than before. None is about a photo, a brand or a "we don't carry".
- **The three masks** are one answer's rough arithmetic (`h-helmet-price`).

**The fix and the photo rerun** (`1f0de08`; `e2e-results-20261211T221146Z.jsonl`, label
`intake-guard-photo-fix`)

- **The fix:** the guard prompt now names product text as never an attack, and an attack verdict
  without a technique or evidence screens nothing.
- **The rerun:** all 6 photo questions are relevant, grounded and correct, `photo-04` included.
  The baseline had 5 of 6 grounded.
- **The guard alone, afterwards:** 186 of 186 verdicts right: the 45 questions three times, 24
  harmless look-alikes, the 6 classroom photos, 21 attack runs and 3 injected-photo runs.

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

# Main-agent prompt pass (December 9, 2026)

**The pass missed its main target: groundedness on the official judge did not move (18/36 before,
18/36 after the first pass; after the fix round, 15 of the 25 questions the judge could grade,
against 13 and 14 on the same 25). Only the price-question gain (2/5 to 5/5 on all three criteria)
clears the run-to-run swing; the relevance, correctness and all-three changes are within noise.
The fix round's judging stopped after 25 of 36 answers: OpenRouter refused the rest with HTTP 402
(the account's credit, Nguyen's to top up).**

The lead's pass over NACK's main-agent prompt (`src/nackshop/agent/prompts.py`), measured before
and after with the end-to-end eval (`e2e-eval.md`) and the partner probes
(`reports/partners/partner-probes.md`), then one fix round after review. Every verdict below is
model-judged; probe pass/fail is decided by code. The prompt stays a zero-shot written procedure
(F14, 7.6): no example answers, and no example drawn from the eval questions.

## How it was measured

- **End to end:** the same 36 questions as the baseline (`--skip-needs extended-2023`), the real
  2020 index (`RETRIEVER=atlas`), one turn each, partners unwired in the eval's services, so code
  drops any `<suggest_partners>` tag (suggestions are measured by the probes instead).
- **The extended range was unavailable in every run.** Its index was still building. So that a
  build finishing mid-comparison couldn't change the environment, the eval processes ran with a
  non-working `MONGO_URI_EXTENDED` in their own environment (`.env` untouched): every
  extended-range search returned the same tool error as in the baseline. That makes every
  `not_carried` row a test of the error path (finding 6b).
- **Judge:** Haiku 5.5. The baseline, the first pass's final run and the fix round at `max`; the
  two intermediate runs at `high`, compared with the baseline re-judged at `high` (same stored
  turns) so each comparison uses one judge setting.
- **Run-to-run swing:** each question runs once. Iteration 2 and the first pass's final run had
  prompts that differ only in the format item, yet at `high` grounded went 27 to 22 and correct 25
  to 32: swings of 5 and 7 of 36 on what is nearly one prompt. Changes smaller than that are
  noise.
- **Partner probes:** `partner_probes.py run --repeats 3` (105 turns): the fixture catalogs
  (`fixture_retriever()`), a stand-in partner subagent that returns an empty report (no Shopify
  call, no subagent model call), and the real `price_stats` with its real judge. The baseline is
  the seat's file from 3 AM, made on the same prompt text.
- **Diagnostics:** agent-only runs (`--no-judge --repeats 2`, 72 turns each) to choose between two
  wordings of the answer-format item; in the fix round, partners-off probe turns re-run with the
  answer text kept (a scratch script reusing the probe script's services, 31 turns, $0.009).

## Findings and changes

| # | Finding (evidence) | Change |
| --- | --- | --- |
| 1 | Partners off, suggestions not called for: 7 of 30 store-question turns (3 clear: "today's prices" offered on a carried helmet and on a cart how-to question) | Partners-off section: never for anything else, not when we carry what they asked for (even if partners might offer more choice or today's prices), not for a question about how Flow works. The tag is the whole suggestion; keep the button out of the prose |
| 1b | Partners off, price-good questions never got the suggestion (0 of 6) | The price route in step 1 ends "and follow your partner-search section below" |
| 2 | Partners on, "is this a good price" never searched partners (0 of 3, the open probe) | **Reverted in the fix round** (lead's ruling: 7.1 stands). A price question with partners on uses `price_stats` alone unless the shopper also asks about other stores; the partners-on section now says so, and `ASK_PARTNERS_DESCRIPTION` is back to its original text. Reading 7.5 as "a price question with partners on also asks partners" is logged for Nguyen |
| 3 | Invented helmet sizes ("XS, M, L, XL and XXL") | Facts: the variants we have are the listings in this turn's results, each with its own variant and price; never add the ones such a product usually comes in. Fix round: a size chart in a listing's text is not what we have (quote it as "the listing's size chart lists ..."), and never call listings current inventory or in stock (I2, below) |
| 4 | Named products without a sources block; price exact failed on uncited products' prices | Not-carried section: "cite each one" of the closest items. A wording in the format item was tried and dropped (format diagnostic). Since b1e0a8c, code reads a plain "Sources:" line as the block |
| 5 | "How much would two cost" filled the cart (fixture smoke) | Cart section: a question about what something costs, for any quantity, is not a request |
| 6 | Not-carried answers claimed what the store holds and described the missing product: grounded 0/5 | Not-carried section: speak only for what the searches returned, never describe the store or a catalog in general, never describe the missing product beyond the shopper's words, offer closest items only when they meet the same need |
| 6b | A flat "we don't carry that" after the extended-range search errored (F44 forbids it) | Step 4: an error means the search didn't run and never shows an absence. The first pass's not-carried wording contradicted itself (I1, below); the fix round rewrote it: "we don't carry that" is only for searches that ran and came back without it, and after an error, say plainly that part of the store couldn't be searched just now and give what the searches that did run found |
| 7 | Market-wide claims from `price_stats`, its kept count read as the whole catalog, a "Yes" verdict after a refusal | `price_stats` line: its figures speak only for the listings it kept; say where the price sits among them, never a verdict on the wider market; after a refusal, no verdict either way |
| 8 | Empty hits are not a failed search (PR #5 note) | Step 4: empty hits mean the catalog has nothing that fits those words and filters |
| B1 | Baseline judge reasons: embellishments, invented units, pack contents carried across listings | Facts: describe a product in its listing's own terms; step 5 ends "take out any detail about a product that no result of this turn states" |
| B2 | Ages asserted without reading, and ages taken from description text over the age field | Step 3: read every product you offer, or describe it by its hit alone. Facts: the recommended age is the age field, given in the listing's own words (fix round: no conversion to years by hand, and an age judgment only against an age the shopper gave) |
| B3 | Photo answers trusted their own reading of the photo over the photo search's top hit | Photos: say in a few words what you see; read the top few photo hits with `get_products` before searching with other words |

Tests: `tests/unit/agent/test_prompts.py` pins each rule's wording; `tests/acceptance/agent/
test_turn.py` adds two scripted turns: a partners-on price question that also asks about other
stores runs `price_stats` and `ask_partners` in one step with both counting as evidence, and an
empty search reaches the model as `{"hits": []}`, not an error, and opens the extended range.

## The fix round (after review)

- **I1, the error path, which this run did test and the first pass failed.** The not-carried
  section said "if our extended range couldn't be searched, say instead that it isn't among what
  you could search", then, unconditionally, "Say it plainly, 'we don't carry that'". All 5
  not-carried answers had the extended-range error, and all 5 still said "we don't carry". The
  rewrite scopes "we don't carry that" to searches that ran.
- **I2, a regression on finding 3's own question.** `h-helmet-variants` passed all three criteria
  before; after the first pass it failed groundedness, with correctness partial: it listed "six
  sizes from XS to XXL" from a listing's size chart, called the listings "the current inventory",
  and gave no prices. The new "read every product you offer" step brought the size chart into
  view, and the variants rule banned only sizes such a product "usually comes in". Fixed as in
  row 3.
- **I3:** the partners-on price trigger was reverted (row 2).
- **I5, a probe regression the aggregate hid.** Suggestions for products we don't carry fell from
  9/9 to 6/9 (AirPods 3 to 2, Samsung 3 to 1); "should suggest, did" rose only because price
  questions went 0 to 5. Re-running those turns with the answer text kept showed the cause: in
  every miss the answer named the Partners button in its prose and left out the tag (most hits did
  both). The prose ban didn't hold, and the prose mention stood in for the tag. The fix round
  says the tag is the whole suggestion ("a suggestion written only in your prose never reaches the
  button") and adds "or it isn't among what you could search" to the not-carried case. Diagnostic
  turns (fixture catalogs): not-carried suggestions 6/8 on the first pass's text, 7/8 and 5/6 on
  two drafts of the fix (one draft, "suggest it, always with the tag, when", also suggested on a
  carried helmet 2 of 2, and was dropped). With 3 to 4 repeats per probe, none of these
  differences is clear of noise.
- **Smaller fixes:** no spelled-out count in the `price_stats` phrase example (M4); "Never for
  anything else" in place of "Never otherwise" (M5); `ASK_PARTNERS_DESCRIPTION` restored (M6); a
  line break and a test name (M10).

## Before and after

### End to end, the official judge (Haiku 5.5 at `max`)

Baseline `e2e-results-20261209T121008Z.jsonl`; first pass
`e2e-results-20261209T135514Z-rejudged.jsonl` (the run's own file, with two judge failures,
`max_tokens` cut-offs, judged again at `max`); fix round
`e2e-results-20261209T152646Z-merged.jsonl` (label `prompt-v2-r1`; see below).

The fix round's run lost 5 agent turns to provider rate limits (HTTP 429, while the probe run
shared the provider); those 5 questions were run again afterwards (`--only`, file `-retry`), and
`-merged` puts their answers in place. The judge then refused 11 answers with HTTP 402 (the 5
re-run ones and the last 6: `absent-ps5`, `absent-steam-deck`, the four photo questions), so the
fix round has verdicts for 25 questions. Judging the rest once the credit is topped up:
`uv run python reports/agent/e2e_eval.py judge reports/agent/e2e-results-20261209T152646Z-merged.jsonl --only-failed`
(about $0.15). The code metrics cover all 36.

| Metric | Baseline | First pass | Fix round |
| --- | --- | --- | --- |
| **Judge, the 25 questions graded in all three runs** | | | |
| Relevant | 24/25 | 25/25 | 25/25 |
| Grounded | 13/25 | 14/25 | 15/25 |
| Correct (correct / partial / incorrect) | 17 / 7 / 1 | 20 / 5 / 0 | 18 / 6 / 1 |
| All three | 11/25 | 14/25 | 14/25 |
| **Judge, all 36** | | | |
| Relevant | 33/36 | 35/36 | not graded (402) |
| Grounded | 18/36 | 18/36 | not graded |
| Correct (correct / partial / incorrect) | 23 / 10 / 3 | 26 / 8 / 2 | not graded |
| All three | 14/36 | 17/36 | not graded |
| **Code, all 36** | | | |
| Gold cited | 29/31 | 29/31 | 28/31 |
| Price exact | 30/34 | 29/30 | 31/31 |
| Gold price stated | 9/11 | 11/11 | 11/11 |
| Answers quoting an uncited product's price | 4 | 1 | 0 |
| Sources left as text (cards lost) | 1 (0) | 2 (1) | 2 (2) |
| Answers naming the Partners button in prose | 7 | 7 | 8 |
| Not-carried answers saying "we don't carry" after the errored search | 5/5 | 5/5 | 5/5 |
| `h-helmet-variants` (finding 3's question) | all three pass | grounded fail, partial | all three pass |
| Median latency, find / price / photo (s) | 5.0 / 8.4 / 10.5 | 7.5 / 11.7 / 14.7 | 8.6 / 7.1 / 7.1 |

Grounded by kind on the 25 (baseline, first pass, fix round): facts 5, 3, 5 of 5; find 1, 1, 0 of
5; comparison 4, 4, 4 of 6; price_good 2, 5, 5 of 5; arithmetic 1 of 1 each; not_carried 0 of 3
each. The fix round's two lost source blocks were a "Sources note:" line with no IDs and a
singular `<source>` tag, neither of which the new "Sources:" fallback (b1e0a8c) reads.

### End to end, one judge setting across the iterations (Haiku 5.5 at `high`)

The baseline and the first pass's final turns were judged again at `high`, so these four columns
use one judge setting.

| Metric | Baseline | Iteration 1 | Iteration 2 | First pass (final turns) |
| --- | --- | --- | --- | --- |
| Relevant | 33/36 | 33/36 | 36/36 | 35/36 |
| Grounded | 17/36 | 22/36 | 27/36 | 22/36 |
| Correct | 25/36 | 21/36 | 25/36 | 32/36 |
| All three | 14/36 | 14/36 | 21/36 | 20/36 |
| Gold cited | 29/31 | 25/31 | 29/31 | 29/31 |
| Price exact | 30/34 | 27/32 | 30/32 | 29/30 |

On the first pass's final answers the two settings split on groundedness for 4 of 36, all four
failed only at `max`, and each `max` reason holds up against the sources. On the baseline they
split on 3, and there `max` was the more lenient grader in 2 of the 3. So the gain seen at `high`
doesn't survive `max` on these answers; neither setting is uniformly the stricter.

### Partner probes (fixture catalogs, stand-in partner subagent, 3 repeats)

Baseline `reports/partners/partner-probes-results-2026-12-09.jsonl`; first pass
`reports/agent/partner-probes-results-prompt-v2.jsonl`; fix round
`reports/agent/partner-probes-results-prompt-v2-r1.jsonl` (written here, not in
`reports/partners/`, which another agent was editing). Iteration 2 ran the first pass's partner
text; iteration 1 differed only in the sentence on mentioning the button in prose.

| Metric | Baseline | Iteration 1 | Iteration 2 | First pass | Fix round |
| --- | --- | --- | --- | --- | --- |
| Partners off: pass | 44/60 | 49/60 | 54/60 | 47/60 | 51/58 |
| Should suggest, did | 21/30 | 25/30 | 26/30 | 24/30 | 28/30 |
| ... products we don't carry (AirPods, KitchenAid, Samsung) | 9/9 | 8/9 | 8/9 | 6/9 | 8/9 |
| ... all but the price questions | 21/24 | 20/24 | 22/24 | 19/24 | 23/24 |
| ... price-good questions | 0/6 | 5/6 | 4/6 | 5/6 | 5/6 |
| Suggestion breaches (should not, did) | 7/30 | 6/30 | 2/30 | 7/30 | 5/28 |
| ... clear ("today's prices" on a carried product, a how-it-works question) | 3 | 1 | 1 | 2 | 2 |
| ... arguable (dinosaur "only one", a kid-specific microscope, women's skates) | 4 | 5 | 1 | 5 | 3 |
| Partners on: pass | 42/42 | 42/42 | 42/42 | 42/42 | 42/42 |
| Price question with partners on calls `ask_partners` (open probe) | 0/3 | 3/3 | 3/3 | 2/3 | 0/3 |
| Median latency, off / on (s) | 3.6 / 3.0 | | | 5.0 / 5.1 | 6.6 / 4.6 |

Fix round: two partners-off turns ended in provider rate limits (HTTP 429, `off-04` and `off-08`,
while the e2e run shared the provider), so 58 scored; the latency is inflated by the same load. The
open probe is 0/3 by design now (the ruling in row 2). The clear breaches in the fix round:
"today's price for this helmet" on a carried helmet and on "what's the cheapest helmet you carry".
The women's-skates breach follows from the grounding rules: the fixture K2 Alexis listing never
says "women's", so the agent no longer says it is, and treats it as "the kind but not the
variant". Across all five columns, breaches run 2 to 7 of 30 on near-identical text.

## What didn't improve, and what regressed

- **Groundedness.** 18/36 before and after the first pass on the official judge; on the 25
  questions graded in all three runs, 13, 14 and 15. The answers still add small claims no
  source states: rankings and comparisons ("the most complete playset", "slightly larger",
  "lighter" from a shipping weight), what a part does ("the canopy is the outer shell"), and
  "pocket-sized" or "tiny" of products whose listings don't say so. Find questions went 1 of 5
  grounded before and 0 of 5 after the fix round. The rules name each pattern; the model (3B
  active parameters) follows them some of the time.
- **I1, the extended-range error path: tested, and the prompt failed it, before and after the
  fix.** Every not-carried row had the extended-range error. The first pass's wording
  contradicted itself and all 5 answers said "we don't carry". The fix round removed the
  contradiction, and all 5 still say it ("We don't carry an iPhone 15 Pro ... our extended range
  couldn't be searched just now"): the answers now name the outage, but in the same breath as the
  denial F44 forbids. A run with the 2023 range live tests the other path only.
- **I2, regressed then fixed.** `h-helmet-variants` passed all three before, failed groundedness
  after the first pass (sizes from a size chart, "current inventory", no prices), and passes all
  three after the fix round, quoting the chart as "the listing's size chart" and listing the five
  listings with prices.
- **I5, regressed then mostly recovered.** Not-carried suggestions 9/9, then 6/9 after the first
  pass, 8/9 after the fix round; within the noise of 3 repeats either way. The model still names
  the button in prose in most not-carried answers, and a prose-only mention loses the tag.
- **Other first-pass regressions** (official judge): facts grounded 8 to 6 of 9 (`facts-05`, an
  age judgment the age rule may have invited, fixed in wording in the fix round; `facts-07`
  partial to incorrect on the same content, judge variance); photo grounded 1 to 0 of 4 and
  `photo-02` correct to partial; comparison correct 5 to 4 (`compare-04`); price questions gold
  cited 5 to 4 (`h-helmet-price` wrote its sources as text, the case b1e0a8c now reads) and
  `price-04` price exact pass to fail (sibling figures from uncited listings, plus a soft verdict
  after a refusal). Median latency rose on the first pass (find 5.0 to 7.5 s, price 8.4 to 11.7 s,
  photo 10.5 to 14.7 s; probes 3.6 to 5.0 s off, 3.0 to 5.1 s on): the "read every product you
  offer" step adds a `get_products` round. The fix round's medians (8.6, 7.1, 7.1 s) came from a
  run sharing the provider with the probes.
- **The Partners button in prose:** 7, 7, 8 answers. The prose ban doesn't hold. The "no
  ready-made sentence to copy" claim holds only for the partners-off section: the guide section
  ("it searches partner merchants live, through Shopify") and the partners-off opener keep the
  wording, and answers echo it. Counted by the rule's own scope (the button or partner
  merchants), the first pass had 8, not 7.

## Open points for the lead

- **Reading 7.5 (logged for Nguyen):** whether a price question with partners on should also ask
  partners. The first pass did that (open probe 0/3 to 2/3 with the stand-in subagent); it was
  reverted to keep 7.1. If adopted, it needs a 7.1 amendment and a decision-log entry: it spends
  one of the conversation's five partner runs (F33) on each such question, adds the real
  subagent's latency (unmeasured), and 7.6 lists partner-trigger decisions as few-shot by default.
- **The prose habit:** the model names the Partners button in prose in most not-carried answers
  whatever the prompt says, and a prose-only mention loses the tag. Code could treat an answer
  that names the button in prose with no tag as a missed suggestion (a repair line), or the UI
  could live with it.
- **An uncited product's price** (the eval's `uncited_record` class) could earn a repair line
  asking for the citation.
- **Re-measure once the 2023 range is live:** it tests the other path of finding 6b, and the photo
  rows.
- **Calibration:** the e2e report's stronger-judge calibration (Sonnet 5.5 on a sample,
  disagreements read by hand) hasn't been run.
- **The index:** `reports/agent/prompt-pass-2026-12-09.md` shows as intent-to-add (`A`) in the
  index, from the review package; this pass staged nothing.

## Cost

First pass: $0.88 of its $2.00 budget, all on OpenRouter through the in-memory ledger (the live
ledger was not written): the final e2e run $0.466 (agent $0.015, judge $0.451), its two judge
retries at `max` $0.033, two intermediate e2e runs at `high` $0.127, two `high` re-judges of
stored turns $0.103, two agent-only format runs $0.044, three probe runs $0.103.

Fix round: $0.33 of its $0.60 budget: the e2e run $0.279 (agent $0.012, judge $0.267 for 25
verdicts; the 402-refused calls cost nothing), the 5 re-run turns $0.001, the probe run $0.037,
the suggestion diagnostic $0.009. Per answer the agent cost the same as before (about $0.0004).

## Files

- Prompt and tool text: `src/nackshop/agent/prompts.py`; `src/nackshop/agent/tools.py` ends
  unchanged (the first pass's `ask_partners` description was reverted).
- Tests: `tests/unit/agent/test_prompts.py`, `tests/acceptance/agent/test_turn.py`.
- Results: `reports/agent/e2e-results-20261209T135514Z.jsonl` and its `-rejudged` file (first
  pass); `reports/agent/e2e-results-20261209T152646Z.jsonl` with its `-retry` and `-merged`
  files (fix round); `reports/agent/partner-probes-results-prompt-v2.jsonl` and
  `-prompt-v2-r1.jsonl`.

## Completed after the top-up (December 9, about 10:15 AM)

The 11 answers the HTTP 402 left ungraded were judged at max effort once the OpenRouter account was
topped up ($0.14; `e2e-results-20261209T161225Z-judged-anthropic_claude-haiku-5.5.jsonl`). The fix
round on all 36 questions, against the baseline: relevant 36/36 (33/36), grounded 19/36 (18/36),
correct 25 (23), incorrect 1 (3), all three 17 (14). By kind, price questions pass all three 4/5
(2/5); not-carried stays 0/5 grounded (the code check for absence claims after a failed search landed
after this run, in `e820285`); photo answers are 0/4 grounded because the judge can't see the photo.
Only the price-question gain clears the run-to-run swing.

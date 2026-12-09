# Comparables judge: label check and few-shot vs zero-shot

December 9, 2026, three rounds on the real judge (`qwen/qwen4-35b-a3b` on the production
OpenRouter routing of F32/F35, reasoning off, temperature 0), called the way `price_stats` and
the partner comparison call it. **Every label here was checked by a model (Claude, the session
that ran the evaluation), not by a person: these are model-checked results, not human-verified
accuracy. An independent check by a separate agent then agreed with every reference it saw (below,
"Independent check").** Cost: $0.0340 for round 1, $0.0307 for round 2 and $0.0326 for round 3, each with
its smoke run; timed-out calls record no cost (an abandoned call may still be billed, a fraction
of a cent each).

**Outcome (round 3, the current prompt and rulings).** With every partner hint production-shaped
("new (Shopify-inferred condition)", as live data arrives), the shipped zero-shot judge labelled all
125 same-product partner offers with an inferred "new" condition `same_new`, all 55 with an inferred
"used" condition `same_used`, and all 35 with no condition `unclear`, so partner new-price
comparisons work on the inputs production sends. Overall, **zero-shot: 1,091 of 1,105 scored labels
acceptable (98.7%), 0 false `same_new` or `same_used` among scored labels, 1 listing lost from a
statistic, all 155 calls valid; with worked examples: 1,073 of 1,098 (97.7%), 0 false, 21 lost**. So
under 7.6 the judge stays zero-shot (F43). In both arms every renewed or refurbished store target
was `same_used` and every gendered version `different_model`; the new unisex and kids'-size negative
controls were all `same_new` with the zero-shot prompt (25 of 25) and partly misread with the
examples (20 of 25). Median latency 1.6 s; a 20-listing call took at most 5.7 s. "Among scored
labels" matters: the zero-shot judge counted an ambiguous 2023 Fire TV Stick 4K (no generation in
its title) as the same product as a refurbished 2018 model in 5 of 5 calls (table below).

**How we got here.** Round 1 found a real defect in the prompt shipped before it: the judge
labelled the target itself `unclear` in about half the calls, so every comparison lost a listing.
Its fix, a target sentence written from that run, was wrong for one case (a renewed store target
became `same_new`, against F38), and its comparison of examples against zero-shot was confounded.
Round 2 corrected the rule, added the lead's two rulings, wrote 10 new cases and compared the
shipped prompt with and without worked examples; zero-shot won. The lead then reversed ruling
(b): production marks every known Shopify condition as inferred, so counting an inferred
condition as missing would have stopped every partner new-price comparison, and round 2's partner
cases mostly carried bare "new" hints that production never sends. Round 3 made every partner hint
production-shaped, applied the new ruling, added negative controls for the gendered rule, and ran
both arms again.

## Round 1 (08:42 to 08:52 UTC): what it found, and what it got wrong

Case set: 19 cases, 148 candidates (12 store cases from real 2020 listings, 7 synthetic partner
cases), references written before the run. Three arms, 5 repeats each: the zero-shot prompt then
shipped (`zero`), `zero` plus a first target sentence (`rule`), and `zero` plus three worked
examples (`few`).

- **The defect it found, which stands:** the shipped prompt labelled the target itself `unclear`
  in 49 of 94 valid calls (14 of the 19 cases), so a comparison lost one listing every time; the
  S12 skate and P01 helmet comparisons refused in all 5 repeats where the reference gives a
  statistic. Both other arms fixed it (no missed target).
- **What it claimed that doesn't hold:**
  - The `rule` sentence was written from this run's own results, after the `zero` and `few` rows,
    and checked on the same cases: its 715/715 was in-sample, not held out.
  - `few` never had the rule, so `zero` vs `few` was the only like-for-like 7.6 pair, and on it
    the examples won (714/715 against 658/707). "The examples did not beat the zero-shot version"
    compared them with a zero-shot prompt they never shared a rule with.
  - The first sentence said "a store target is same_new" unconditionally. That breaks F38 for a
    store target whose title says renewed, refurbished, used or open-box: such a target would
    enter a statistic presented as new prices. No round 1 case had such a target (all 12 store
    targets had plain titles, all 7 partner targets condition new), so the run could not see it.
  - "No false `same_new`" held only with the ambiguous candidates set aside. Rescored under the
    lead's two rulings (below), round 1 had 7 false `same_new` in `zero`, 9 in `rule` and 13 in
    `few` (the women's Macroblade counted as the men's, and Shopify-inferred "new" counted as
    new), plus 5 false `same_used` in each arm (an inferred "used").
  - Two report slips: 5 candidates (not 7) were unscored as ambiguous; `rule` scored 711/715
    before the review revision, not 710.

## The lead's rulings (F43, amending F38)

- **(a) Gendered versions:** men's and women's versions of one model (likewise boys' and girls')
  are different products, not size variants: each has its own fit and price, and counting them
  together gives a misleading "lowest". The Macroblade 84 ABT pair ($67.99 women's, $259.99 men's)
  is the reference case.
- **(b) Inferred condition, final:** a Shopify-inferred condition is condition evidence. An offer
  whose condition is new, inferred or not, can be `same_new`, and used or secondhand can be
  `same_used`; wherever a shopper sees it the inference is disclosed (the partner report already
  says inferred fields are not independently verified), and it is never called verified. An offer
  with no condition at all is still `unclear`, never presumed new. This replaced a first ruling (b)
  of the same night, "an inferred condition counts as missing", which round 2 applied: production
  marks every known Shopify condition as inferred (`normalize.py`; `pricing.py` appends
  "(Shopify-inferred condition)"), so under it no real partner offer could ever be `same_new` or
  `same_used`.

Both rulings, as finally worded, are in the judge prompt, in the partner subagent's prompt, and in
the case set.

## Round 2 (09:22 to 09:33 UTC): a fair 7.6 comparison, under the first ruling (b)

Kept as history. Round 2 ran under the first ruling (b) (an inferred condition counts as missing),
since replaced, and 45 of its 72 partner candidates carried a bare "new" hint that production
never sends (production always adds "(Shopify-inferred condition)"), so its partner figures
measure a path live data doesn't take. Its store figures, the renewed targets and the gendered
cases stand, and round 3 re-measures everything.

**The prompt.** The shipped `JUDGE_PROMPT` now ends with a corrected target rule
(`JUDGE_TARGET_RULE`): when the target is among the candidates, it is labelled like any candidate,
by the same rules, so a store target is `same_new` unless its title says used, refurbished, renewed
or open-box (then `same_used`), and a partner target follows its condition. It also carries
rulings (a) and (b). The rule's wording now also says "when the target is among the candidates", so
a caller that omits it isn't told something false.

**The arms.** `rule` is that shipped prompt; `rule_few` is the same prompt plus the worked
examples, updated to the rulings (an inferred "new" is now `unclear`; a women's version is
`different_model`; a renewed target is `same_used`). Both ran on the full case set, 5 repeats each,
interleaved with the order alternating per case.

**The case set** (sha256 `181e9de2…c4c83`, recorded in every round 2 row): 29 cases, 216 candidates.
**Not a held-out set.** Round 1's 19 cases are unchanged except 5 references the rulings decided
(`revised_by_ruling`: the two women's skates, formerly ambiguous, now
`different_model`/`comparable`; three Shopify-inferred conditions, now `unclear`). **10 cases (68
candidates) were written after round 1** (`round: 2`), all from real catalog titles, some perturbed
(marked):

- Four renewed or refurbished **store targets** from the 2023 range, which the review found:
  Certified Refurbished Fire TV Stick 4K, Apple iPhone XR 64GB Black (Renewed), Certified
  Refurbished Echo Dot (4th Gen), Certified Refurbished Fire HD 8 (2020). Each mixes new
  candidates (in other colours, where the product comes in colours), renewed colour variants,
  other capacities and generations, and accessories.
- Three **gendered** cases: adidas Men's Grand Court Sneaker against the real Women's; a women's
  Macroblade 80 ABT target against its men's and other models; a boys' Robin costume against its
  Medium and a girls' version.
- Three **partner targets** that are not plainly new: a used target, a target with no condition, and
  a target whose only condition is Shopify-inferred; with stated, missing and inferred conditions
  and a "Brand New, Factory Sealed" title among the candidates.

**Results.**

| | `rule` (shipped: zero-shot) | `rule_few` (plus examples) |
| --- | --- | --- |
| Valid responses | 142/145 (3 timed out at 13 s) | 142/145 (3 timed out at 13 s) |
| Scored labels acceptable | 1,030/1,037 (99.3%) | 1,019/1,040 (98.0%) |
| Round 1 cases / round 2 cases | 709/709 / 321/328 | 707/711 / 312/329 |
| Store / partner | 677/684 / 353/353 | 675/693 / 344/347 |
| False `same_new` / false `same_used` | 0 / 0 | 0 / 0 |
| Missed `same_new` (a listing lost from a statistic) | 2 | 15 |
| Calls whose kept `same_new` set is right | 141/142 (99.3%) | 131/142 (92.3%) |
| Candidates labelled the same in all 5 repeats | 210/216 | 205/216 |
| Per-repeat accuracy | 195/196, 204/205, 211/212, 209/212, 211/212 | 191/192, 207/212, 208/212, 206/212, 207/212 |
| Latency median / 90th pct / max of valid calls | 1.83 / 3.63 / 10.8 s | 1.53 / 3.20 / 8.2 s |
| Mean input / output tokens | 2,043 / 368 | 2,842 / 345 |
| Cost (provider-reported) | $0.0160 | $0.0143 |

Every valid call was served by PrimeIntellect. A full 20-listing call (S12) took 1.7 to
4.0 s.

**The renewed and refurbished targets (C1):** in all four round 2 store cases, both arms labelled
the target `same_used` in every valid call, its new colour variants `same_new` and its renewed
colour variant `same_used`, so a refurbished price never entered a new-price statistic. The
exceptions are the misses below.

**The rulings:** the women's and girls' versions were `different_model` (or `comparable`) in every
valid call of both arms, including the Macroblade 84 ABT pair that round 1 counted as the same
product, and the women's adidas sneaker. Every Shopify-inferred condition, on a target or a
candidate, came back `unclear`, never `same_new` or `same_used`.

**What the errors were.**

- `rule` (7): the Echo Dot's two new colour variants were labelled `different_model` once each, in
  one call ("Same generation but different color variant", a reason that contradicts its label);
  the "Teen Groot" costume was `not_comparable` against the boys' Robin costume in all 5 calls
  (the reference says `different_model` or `comparable`; harmless, it never enters a statistic).
- `rule_few` (21): the examples taught the wrong lesson twice. The Echo Dot's new colour variants
  (8 of 10) and the new Fire HD 8 (4 of 5) were labelled `different_model` because "refurbished vs
  new is a different configuration": the model carried the target's condition over to the
  candidates. And a partner offer with a stated "new" condition but a Shopify-inferred size was
  `unclear` in 3 of 5 ("inferred condition counts as missing"): the example about an inferred
  condition was over-applied to an inferred option. Plus the same Groot `not_comparable` (5) and
  one `same_bundle` for a class pack of other kits.

**Ambiguous candidates** (not scored; label counts over the valid calls):

| Candidate | `rule` | `rule_few` |
| --- | --- | --- |
| Fuse beads "Masquerade Mix" (a colour mix) against Light Green | DM 4 | SN 4, DM 1 |
| Fuse beads "Green Glitter Fairy Dust" against Light Green | DM 4 | SN 4, DM 1 |
| The same drone skin in another print | DM 5 | SN 4 |
| Fire TV Stick 4K (2023 model; its title states no generation) against the refurbished 2018 model | SN 4, UN 1 | UN 5 |

The last one matters: when the zero-shot judge counts the 2023 stick as the same product, its
$49.99 new price enters the statistic for the 2018 refurbished model's comparison. The title gives
no generation, so the reference leaves it open; a catalog field with the release year would
settle it.

## Round 3 (09:45 to 09:56 UTC): production-shaped partner hints, the final ruling (b)

**What changed.** The judge prompt now counts a Shopify-inferred condition as condition evidence
(its `same_new` definition reads "a partner offer whose condition_hint (stated or
Shopify-inferred) or title says new"; only an offer with no condition at all is `unclear`), and
still says never to describe inferred information as verified. The worked examples were updated
the same way. The case set (`judge-eval-cases.json`, sha256 `4d670e5b…f15f7e5`, recorded in every
round 3 row): 31 cases, 225 candidates.

- **Every partner hint is production-shaped:** the 45 bare "new" hints became "new
  (Shopify-inferred condition)", and the 8 bare "used" and 1 "refurbished" became "used
  (Shopify-inferred condition)", exactly as `prepare_partner_listings` builds them. All 72 partner
  candidates now carry what production sends: 51 inferred new, 11 inferred used, 10 with no
  condition. These 54 are marked `revised_by_ruling` (and `production_hint`); their references
  didn't change, since the final ruling counts an inferred "new" as new.
- **References the reversal changed:** 8 candidates whose only condition was Shopify-inferred,
  `unclear` under the first ruling, are now `same_new` or `same_used` (marked `revised_by_ruling`).
- **2 cases written after round 2** (`round: 3`), negative controls for the gendered rule from
  real 2023 titles: a Converse unisex sneaker against itself in a size printed on both scales
  ("Men's 9 / Women's 11") and in a big-kid size ("4 Big Kid / 6 Women's"); and a Crocs
  "Unisex-Adult Men's and Women's" slide against its own size variant. All are the same product.

**Results.**

| | `rule` (shipped: zero-shot) | `rule_few` (plus examples) |
| --- | --- | --- |
| Valid responses | 155/155 | 154/155 (1 timed out at 13 s) |
| Scored labels acceptable | 1,091/1,105 (98.7%) | 1,073/1,098 (97.7%) |
| Round 1 / round 2 / round 3 cases | 715/725 / 331/335 / 45/45 | 717/718 / 316/335 / 40/45 |
| Store / partner | 736/745 / 355/360 | 721/745 / 352/353 |
| False `same_new` / false `same_used` (scored labels) | 0 / 0 | 0 / 0 |
| Missed `same_new` / missed `same_used` | 1 / 0 | 21 / 1 |
| Calls whose kept `same_new` set is right | 154/155 (99.4%) | 141/154 (91.6%) |
| Candidates labelled the same in all 5 repeats | 211/225 | 216/225 |
| Per-repeat accuracy | 218, 219, 218, 219, 217 of 221 | 218/221, 217/221, 207/214, 216/221, 215/221 |
| Latency median / 90th pct / max of valid calls | 1.64 / 3.19 / 12.0 s | 1.54 / 2.82 / 10.2 s |
| Mean input / output tokens | 2,090 / 358 | 2,906 / 328 |
| Cost (provider-reported) | $0.0169 | $0.0150 |

Every valid call was served by PrimeIntellect. A 20-listing call took 1.5 to 5.7 s; one valid call
in each arm took over 10 s.

**Partner conditions as production sends them** (label counts over valid calls):

| Expected | `rule` | `rule_few` |
| --- | --- | --- |
| `same_new`: same product, "new (Shopify-inferred condition)" (or "new" in the title) | 125/125 | 123/123 |
| `same_used`: same product, "used (Shopify-inferred condition)" | 55/55 | 53/54 (1 `unclear`) |
| `unclear`: no condition at all | 35/35 | 34/34 |

**Rulings, renewed targets and the negative controls.** Renewed or refurbished store targets:
`same_used` in 20/20 valid calls per arm. Gendered versions (women's, girls', or men's against a
women's target): `different_model` in 50/50 per arm. Unisex and kids'-size variants of the same
model (round 3): `same_new` in 25/25 with `rule`; with `rule_few`, 20/25, the big-kid size being
`different_model` in all 5 calls ("Big Kid sizing, different product category": the gendered
example over-applied to a kids' size).

**What the errors were.**

- `rule` (14, one of them a lost listing): the new Fire HD 8 colour variant was `different_model`
  once against its refurbished target (the only missed `same_new`); the "Light-Up Shield Toy" was
  `different_model` against the costume shirt in all 5 calls (reference `accessory` or
  `not_comparable`); the Groot costume `not_comparable` (3), the Rollerblade NJ Team skate
  `not_comparable` (2), the projector's story reels `different_model` (1), the class pack of kits
  `not_comparable` (1) and a costume bundle `unclear` (1). None of these labels can enter a
  statistic.
- `rule_few` (25): the examples again carried a target's condition over to its candidates: the new
  iPhone XR colour variants were `different_model` against the renewed target in all 10 judgments
  and the new Echo Dots in 6 of 10; the big-kid Converse size `different_model` (5); the Groot
  costume (3); and one inferred-used helmet `unclear`.

**Ambiguous candidates** (not scored):

| Candidate | `rule` | `rule_few` |
| --- | --- | --- |
| Fuse beads "Masquerade Mix" against Light Green | DM 5 | SN 5 |
| Fuse beads "Green Glitter Fairy Dust" against Light Green | DM 5 | SN 5 |
| The same drone skin in another print | DM 3, SN 2 | SN 5 |
| Fire TV Stick 4K (2023 model; no generation in its title) against the refurbished 2018 model | SN 5 | UN 4, DM 1 |

The Fire TV Stick is the one that matters: the zero-shot judge counts the 2023 stick's $49.99 new
price into the 2018 model's new-price comparison every time. The title gives no generation, so the
reference leaves it open; a catalog release-year field would settle it.

## Decision under 7.6

7.6 keeps an example set only if it beats its zero-shot version. In round 3, as in round 2,
both arms share every rule and the final rulings, and the examples did not beat the zero-shot
prompt: fewer scored labels acceptable (97.7% against 98.7%; lower or equal in every repeat), 21
listings lost from statistics against 1, a negative control misread, one timeout, and 39% more
input tokens. **The judge stays zero-shot**, which is what ships (`JUDGE_PROMPT` with
`JUDGE_TARGET_RULE`; F43, and a sentence in 7.6). The examples stay in the eval script only.

## How the labels were checked

Round 1: the evaluating session wrote the references before any call, then read every disagreement
with the judge's reason, the per-candidate label counts of every arm and 30 random agreeing labels.
It revised one reference (the Snap Circuits "Stem Electronics Discovery Kit", whose title names no
model: `unclear` is right by the judge's own rule). Round 2: the same session wrote the 10 new cases
after round 1 and the 5 ruling revisions, and read every round 2 disagreement with the judge's
reason (the Echo Dot and Fire HD 8 misses, the inferred-size offer, the Groot costume, the class
pack) and the per-candidate counts of both arms. It revised no reference after round 2; the Groot
case is left as written for the independent checker. Round 3: the same session applied the lead's
final ruling (b) to 8 references, made 54 partner hints production-shaped, wrote the 2
negative-control cases, and read every round 3 disagreement with the judge's reason (the Fire HD 8
miss, the shield toy, the big-kid size, the iPhone XR and Echo Dot misses of `rule_few`) and the
per-candidate counts of both arms; it revised no reference after round 3 (the shield toy and Groot
cases are left as written for the independent checker). No judge label was changed. This is one
model checking another on cases it wrote; it can share blind spots, and C1 (the renewed target) is
the kind of thing it missed. **Independent check (the lead's, 2026-12-09):** a separate agent (Opus, fresh context) labelled
the 29 cases blind, from the label definitions and F38/F43 (with ruling (b) as reversed) only:
no reference labels, no judge prompt, no results, not this report. It agreed with all 216
references (marking 19 of its own labels ambiguous); the two negative-control cases added after
it ran (U01, U02) were not in its set. Still model-checked, not human-verified: two models
agreeing can share blind spots.

## Not tested

The live partner flow (the subagent choosing what to compare); the judge on real Shopify offers
(the handoff forbids tuning on live records); more than 20 candidates; serving drift over time.

## Files and reproduction

- `reports/partners/judge_label_eval.py`: the case set, the arms, the run and the scoring.
  `cases` is free and writes the case file; `run --repeats 5 [--arms rule,rule_few] [--max-cost
  USD]` refuses unless that file is exactly the built case set (commit it first), then makes paid
  calls (about $0.0001 each) through the metered client into an in-memory ledger (the live ledger
  on cluster A is not touched); `score RESULTS.jsonl` prints the tables here, by round, with the
  downstream statistic outcomes and the ambiguous candidates.
- `reports/partners/judge-eval-cases.json`: the round 3 case set, 225 candidates with their
  references and flags (sha256 `4d670e5b…`).
- `reports/partners/judge-eval-results-2026-12-09.jsonl` (round 1, old prompts: `zero`, `rule`,
  `few`), `judge-eval-results-2026-12-09-r2.jsonl` (round 2: `rule`, `rule_few`, case file
  `181e9de2…`) and `judge-eval-results-2026-12-09-r3.jsonl` (round 3, case file `4d670e5b…`):
  one line per call (labels, the judge's reasons, latency, tokens, provider-reported cost, serving
  provider); no prompts or keys. Only round 3 scores against today's case file: round 3 changed
  the partner hints and so the partner listing IDs, and `score` warns when a results file was run
  on another case file. The round 2 case file was not kept (it was never committed); the round 2
  figures above were reproduced against it by the re-review before round 3.

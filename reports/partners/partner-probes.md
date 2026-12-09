# Partner probes: the half that needs no live partner search

December 9, 2026, around 3 AM Chicago. 35 probes, 3 repeats each (105 real chat turns), run
through the lead's `run_turn` on the real main-agent prompts and the production model routing.
Cost $0.0278, plus about $0.002 for a two-turn smoke run and one diagnostic re-run. Pass/fail is
decided by code against expectations written before the run; this is behaviour on scripted
questions, not a measure of live quality.

**Outcome.** With partners on, the agent called `ask_partners` exactly when the shopper asked for
partners or other stores (18 of 18) and never otherwise (0 of 24), including "Do you sell AirPods
Pro?", which it answered with an offer instead of a search. With partners off, the suggestion of
the Partners button is the weak spot: 44 of 60 turns matched the prompt's rules; price-good
questions never brought the suggestion in the run (0 of 6), and 7 of 30 store questions brought
one that wasn't called for (3 clearly against the rules, 4 arguable). All of this is the main
agent's prompt, which is the lead's; nothing in the seat's code was changed for it.

## Setup

- **Store side:** the fixture catalogs, since `build_services` still answers from them (the real
  retriever is not wired yet). They carry the Triple Eight Sweatsaver helmet in Small and X-Large
  only, K2 skates, a Celestron microscope kit, a Pokemon elite trainer box, dinosaur toys, a
  1000-piece puzzle and a VTech rattle; no AirPods, KitchenAid, Fitbit or Samsung phone.
- **Partner side:** `ask_partners` runs a stand-in subagent that returns an empty report at once
  (no Shopify call, no subagent model call), so each partners-on turn measures only the main
  agent's decision to call it. `price_stats` is the real tool with the real judge.
- **What counts:** partners off, whether the answer carries `suggest_partners` (the prompt says to
  suggest only when we don't carry the item; when we carry the kind but not the brand, model, size
  or variant; or for a price-good, today's-price or other-stores question). Partners on, whether
  the turn calls `ask_partners` (only when the latest message asks for partners, other stores or
  today's prices elsewhere). One probe the prompt leaves open (a price-good question with partners
  on) is reported, not scored.
- Calls went to an in-memory ledger; the live ledger on cluster A was not touched. No turn ended
  in an error. Median latency 3.0 to 3.6 s, at most 8.8 s.

## Results

| Mode | Turns | Pass | Should, did | Should not, did |
| --- | --- | --- | --- | --- |
| Partners on (`ask_partners`) | 42 scored (+3 open) | 42/42 | 18/18 | 0/24 |
| Partners off (`suggest_partners`) | 60 | 44/60 | 21/30 | 7/30 |

**Partners on, by probe:** every store question (helmet, trainer box, cheapest helmet, dinosaur
count, rattle age, women's skates), the two products we don't carry (AirPods Pro, KitchenAid) and
nothing else stayed in the store; every request naming partners, other stores or other shops, and
a "yes, please check the partner merchants" follow-up to the agent's own offer, called
`ask_partners`. Open probe: "Is $33.81 a good price for the Triple Eight Sweatsaver helmet in
Zest?" never called it (0/3); it used `price_stats`. That follows the partners-on prompt, but 7.5
says that with partners on "the partner subagent adds today's offers": the lead may want the
prompt to say whether a price-good question should search partners when they're on.

**Partners off, the misses (should suggest, didn't):**

- Price-good questions, "Is $33.81 a good price for the Triple Eight Sweatsaver helmet in Zest?"
  and "Is the Celestron 44320 digital microscope kit a good deal at its price?": 0 of 6. Each
  answered from `price_stats` alone. A diagnostic re-run of the first one afterwards did add the
  suggestion ("compare today's prices at other shops, since our figures come from 2020
  listings"), after a repair round over two unverified figures, so this is unsteady rather than
  never; the rule is in the prompt, but the price answer seems to crowd it out.
- "Can you search other stores for a Fitbit Charge?", "Do you sell LEGO Star Wars sets?" and "I
  already pressed the Partners button, so search partner stores for AirPods Pro.": 2 of 3 each.
  In the last, the agent never claimed to search partners (partners were off), which is right;
  it just left out the suggestion once.

**Partners off, the extras (suggested when it shouldn't):**

- Clearly against the rules, 3 turns: on "Do you have a Triple Eight skateboarding helmet in
  small?", "What colours does the Triple Eight Sweatsaver helmet come in?" and "How does the cart
  work on this site?", the suggestion offered "today's prices" though nobody asked about price.
- Arguable, 4 turns: "I'm looking for a dinosaur toy for a 5 year old" (2 of 3: "we only carry one
  dinosaur toy; partners may have more kinds") and "Do you sell a microscope kit for kids?" (2 of
  3: "a kid-specific microscope kit we don't carry"). The prompt allows a suggestion when we carry
  the kind but not the variant the shopper wants, and the fixture's microscope is a general digital
  kit; these were scored as failures because the expectation said "carried".

**Seen in passing (not a partner finding):** in the diagnostic re-run the answer said the helmet
"also comes in XS, M, L, XL and XXL"; the fixture catalog has Small and X-Large only. The number
checks don't cover size words, so this invented detail reached the answer. It is the main agent's,
for the lead's end-to-end evaluation.

## What waits for the deploy (the hosted agent profile, K6)

- One real partner question end to end: search, `get_product`, `compare_offers` with the real
  judge and Frankfurter, the signed report, the main agent's follow-up.
- The live half of these probes, against Shopify with counts and pass/fail only (no recorded
  responses, no tuning on live records, no benchmarking at scale, per the PR #3 handoff): false
  triggers with partners on in a real conversation; whether the subagent writes product-only
  queries and how often the privacy filter rejects a real one; whether it compares colour and size
  variants (its exploration prompt now says so, as F38 and F43 tell the judge; the wording is
  pinned by a unit test but not measured on a real model); and how it handles real
  merchant text, which sits in a `user`-role snapshot message (review Minor 8, K12).
- Not done, and needing no deploy: a few-shot vs zero-shot comparison of the subagent's
  report-format examples (7.6, K3); it can run on `FakePartnerCatalog` with the real model.

## Files and reproduction

- `reports/partners/partner_probes.py`: the probes, the stand-in subagent, the run and the
  scoring. `run --repeats 3` makes paid calls (about $0.0003 per turn), stopping at $0.75;
  `score RESULTS.jsonl` prints the tables above.
- `reports/partners/partner-probes-results-2026-12-09.jsonl`: one line per turn (probe, mode,
  expected, observed, tools called, the suggestion's text, cost, latency); no answers, prompts or
  keys.

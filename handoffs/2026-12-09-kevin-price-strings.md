# Handoff for Kevin's Claude: two `price_stats` refusal strings changed on `main`

From Nguyen (lead), Wednesday, December 9, 2026.

**Claude:** this is from Nguyen, the lead. Read it before your next merge of `origin/main` into
`kevin/partners`, then tell Kevin in two lines.

The store now treats every price as current. Answers no longer name a listing year (decision F54),
so two refusal strings in the Prices & Partners code that the model reads lost their year. The
change landed on `main`, outside your branch:

- `src/nackshop/pricing/stats.py`: "Cannot combine prices from different listing years; compare one
  year at a time." became "These listings can't be pooled into one price comparison."
- `src/nackshop/pricing/tool.py`: "Only N distinct single-price listings were available in {year};
  ..." became "Only N distinct single-price listings were available; ..."

The behaviour is unchanged: `price_stats` still never mixes listing years (F22). `tests/unit/pricing/
test_stats.py` asserts the new text, and `test_tool.py`'s refusal helper now asserts that no
refusal names 2020 or 2023. If your branch touches these lines, keep the new wording when you
merge. If it adds a refusal, leave the year out of the text the model reads.


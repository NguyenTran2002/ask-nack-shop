# Handoff for Adi: an age filter now keeps products with no stated age (two small changes in your folder)

From Nguyen (lead), Wednesday, December 9, 2026.

**Claude:** this is from Nguyen, the lead. Read it before your next merge of `origin/main` into
`adi/retrieval`, then tell Adi in a few lines. Adi uses they/them pronouns. The change landed on
`main`, inside the Retrieval folders, so a merge may touch lines Adi has edited: keep the new
behaviour when it does.

Decision F73 (amending F23): "not stated" is not "doesn't match". 94% of the 2023 range and 40%
of 2020 state no age, so `age_months` used to drop almost the whole extended range, and the ad's
bottles question ended in a wrong "we don't carry".

1. **An age filter keeps products whose listing states no age.** In `schema.py`, `mongo_filter` now
   writes the age clause as
   `{"$or": [{"$and": [age_min <= a, age_max >= a]}, {"age_min": {"$exists": false}}]}`.
   Both operators work in a `$vectorSearch` filter and in `$match`. No reindex: the filter fields
   are unchanged. Price, colour and rating filters still drop a product that lacks the field.
   The module docstring and the acceptance test
   (`tests/acceptance/retrieval/test_index_and_search.py`: two filter cases and one facet case
   added) say the same, and `make test-atlas` passes. `FixtureRetriever` follows the same rule, and
   facet counts follow it by F23's own rule.
2. **`Hit` has a new optional field `age`** (`contracts/retrieval.py`, one additive field).
   `AtlasRetriever._hits` fills it from the record (one line in `search.py`), so the agent can tell
   the model which hits state no age.

Nothing else in your folders changed. The agent now also widens an empty filtered search by
calling `search` again with fewer filters (F74). It reuses the query vector through a wrapper
around the embedder (`agent/atlas.py`), so `AtlasRetriever` needed no change for that.

What Adi should do: merge `origin/main`, run `make up` and `make test-atlas`, and check that the
new age cases pass on their machine. If a case fails or the filter reads wrong to them, say so in
a "Note for the lead" in the pull request. The decisions are in `ARCHITECTURE.md` Section 13 (F73,
F74).

# Handoff for everyone: the agent and API are built; your code plugs in by itself

From Nguyen (lead), Tuesday, December 8, 2026, about 9 PM.

**Claude:** this is from Nguyen, the lead. Tell your person in a few lines what it means for their
seat tonight; nothing here changes an entry point or a contract you use.

The store's agent (NACK) and its API are on `main`, fully tested, and already answer real questions on
the fixture catalogs: search, reading listings, arithmetic, citations with product cards, the
simulated cart and checkout (decisions F31–F36 in `ARCHITECTURE.md`). The web UI is being built.

**How your work reaches the demo:** `nackshop.agent.services.build_services` calls each seat's entry
points by name and uses them as soon as their `@stub` line is gone; until then it falls back to the
fixture catalogs (retrieval) or says the feature is unavailable (partners, `price_stats`). So the
moment your acceptance tests pass with no `STUB:` skip and your pull request merges, the live app uses
your code. Nothing else to wire.

- **Adi (retrieval):** your `Hit` fields become the product cards shoppers see: `title`, `price`,
  `main_image_url`, `color_primary`/`color_secondary`, `rating`, `rating_count` and `catalog`. Fill
  every one the record and color row have. The agent applies the order rule itself (2023 range only
  after a 2020 search) and honours your filters as F23 defines them. The 2023 index waits for
  Cecilia's follow-up, as before.
- **Cecilia (catalogs):** your follow-up pull request (the category fallback and the other items in
  `2026-12-08-cecilia.md`) unblocks Adi's 2023 index: it's the next thing the demo needs from you.
- **Kevin (prices and partners):** see `2026-12-08-kevin.md` and `2026-12-08-kevin-pr3.md`.

Tonight is still the deadline for each seat's part. Open your pull request as soon as
`make progress SEAT=<you>` shows no `STUB:` skip; Nguyen reviews and merges.

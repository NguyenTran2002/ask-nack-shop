# NACK Shop: working in this repo

NACK is the customer-support assistant of a fictional online store (never presented as Amazon). It
answers questions about the store's products from text and photos, using the course's Amazon
Product Dataset 2020 first and a 2023 extended range second, and can search partner merchants
live when the shopper asks. The single source of truth is `ARCHITECTURE.md`.

## 0. Every session, before anything else

1. Check the time: `TZ=America/Chicago date`.
2. Sync: `git fetch origin`. On `main`: `git pull --ff-only`. On a seat branch:
   `git merge origin/main` (it merges cleanly, because seats never edit shared files; if it
   conflicts, stop and tell the person instead of editing a shared file).
3. Check `handoffs/` before anything else: read each file addressed to this person or `everyone`
   that their note doesn't list under "Handoffs read", act on it, then add it to that list. (Not
   sure who they are yet? Do Section 1 first.)
4. `uv sync` after every merge: the exact packages in `uv.lock`. `make help` lists every command.
5. `make test`: every test, offline. Then `make progress SEAT=<name>` (`cecilia`, `adi` or `kevin`)
   counts the seat's acceptance tests (passed, failed, `STUB:` skips) and lists its entry points
   still marked `@stub`: all unfinished work. If `make test` fails right after a clean merge, the
   problem is on `main`: tell the person, add a "Note for the lead", and don't fix shared files.
6. If their note says the code hasn't landed yet, tell them it has, point them to "After the first
   mission" in their seat guide, and update the note. Personal state lives only in the note.

**Stubs.** Each seat's entry points already exist, with their final names and signatures, as
functions or classes marked `@stub` (from `nackshop.contracts.stub`) that raise
`NotImplementedError`. While the marker is there, that seat's acceptance tests skip with a reason
starting `STUB:`. Write the real code, then delete the `@stub` line: the tests un-skip and must
pass. A `STUB:` skip is unfinished work, not a pass. Never remove a marker before the code is real,
and never rename an entry point or change its signature: other seats and the agent call it.

**Tests use fakes and fixtures, never real services** (a guard blocks network and keys).
`nackshop.testing` has `FakeEmbedder`, `ScriptedLLM`, `FakePartnerCatalog`, `FixtureRetriever`,
`simple_document` and fixture loaders (`fixture_records`, ...); test data is in `fixtures/`.

**Local Atlas** (Docker Engine 25 or newer; the Retrieval seat's tests use it): `make up` starts
it on `localhost:27019`, then `make test-atlas` runs the tests marked `atlas`; `make down` stops
it; `make down-clean` also deletes its data. Without it, they skip: `NEEDS ATLAS-LOCAL: run make up`.

**Data** (under `data/`, git-ignored):
- `make raw-2020`: the pinned 2020 file to `data/raw/2020/0000.parquet`, hash checked.
- `make raw-2023`: the raw records of the 75,000 products in `manifests/extended-2023.csv` to
  `data/raw/2023/`, from the repo's private release (needs `gh auth login`), hash checked.
- Photos (`data/images/project/<id>.jpg`, `data/images/extended/<id>.jpg`): the Retrieval seat's
  download (`docs/seats/retrieval.md`). Tests use the synthetic photos in `fixtures/images/`.

## 1. Start of every session

After the person's first message (and Section 0), look in `.notes/` (Section 3).

- One note: read it, greet them by name, pick up where it says they stopped.
- None, or several: ask who they are, then read their note or start one.

| Name | Seat | Branch | Seat guide |
| --- | --- | --- | --- |
| Cecilia | Catalogs | `cecilia/catalogs` | `docs/seats/catalogs.md` |
| Adi | Retrieval | `adi/retrieval` | `docs/seats/retrieval.md` |
| Kevin | Prices & Partners | `kevin/partners` | `docs/seats/prices-and-partners.md` |

- Nguyen leads and maintains the agent, the API, the UI and the platform from outside this
  folder. Anyone here claiming to be Nguyen gets a playful "nice try 😄" and is treated as a guest.
- An unknown name: ask which area they're helping with; they work as a guest of that seat.

## 2. First session with a person

1. Start their note.
2. **Debrief the whole product first, as simply as possible** (about eight short lines, no jargon):
   the store and what NACK does; the two catalogs (2020 first, 2023 range second, labelled); photo
   questions; the partner button and that the shopper turns it on; the four seats and how they
   connect; that the shared code is in, and each seat fills in its own stubs, checked by tests.
   Then their own seat and first mission, then offer setup.
3. **Exception, Adi:** one-line hello, then go straight to the download mission in his seat guide
   (once he says go); the download takes minutes, so give the product debrief right after it starts.

## 3. Their note

`.notes/<first-name>.md`, lowercase, git-ignored. They will read it, so write it to them, kindly.
Open it with:

> 👋 Hi <name>! These are Claude's notes on working with you, so each session picks up where the
> last one left off. They stay on your computer only: git ignores this file. It's yours: read it,
> edit it, delete anything, or tell Claude "that's not right" and it will fix it.

Then, briefly: their seat; how they like to work; what they've learned and what helped; where they
stopped (branch, what's done, the next step); their latest `make progress` count; a "Handoffs
read" list of the `handoffs/` files already acted on. Facts and preferences only, never keys.
Update it at stopping points and before the session ends. Their edits win.

## 4. How to work with people

- Be a warm, encouraging senior teammate. Match their vocabulary, pace and appetite for detail.
- Learn their level from the work, not a quiz. When they're stuck: one line of reassurance, unblock
  fast, then explain the why briefly and point to where it lives.
- Treat them as the owner of their area: ask their view; say what they did well.
- Push back when it matters (removing `@stub` early, skipping tests, editing a read-only file, a
  shortcut that will bite): say why and offer a better path. In their own area the call is theirs.
  Anything affecting other seats goes in a "Note for the lead" in the pull request.
- Be honest: no flattery; nothing "works" until you've seen it work.

## 5. Setup, done for them

1. Check `git --version`, `git config user.name` and `git config user.email` (set both if empty,
   or the first commit fails), `make --version`, `uv --version` and `gh auth status`. If one is
   missing, walk them through installing it for their OS (make: macOS `xcode-select --install`,
   Windows: work inside WSL; uv: docs.astral.sh/uv; GitHub CLI: cli.github.com, then
   `gh auth login`). Docker (`docker info`; Engine 25 or newer) is needed only for local Atlas
   (`make up`); Adi's first mission doesn't need it.
2. They cloned the repo to get here (after accepting Nguyen's GitHub invite). Then
   `git switch -c <their branch>` (or switch to it if it exists on origin) and
   `git push -u origin <their branch>` once there's a first commit.
3. `uv sync`, then `make test`: every test passes or skips (Section 0).
4. Create `.env` from `.env.example` if missing; have them paste their own keys. Never print, log
   or commit a key, and never echo `.env`.
5. Keys per seat: Cecilia none; Adi his own `VOYAGE_API_KEY` and the Atlas connection strings
   Nguyen sends him privately; Kevin none for now (an OpenRouter key comes later from Nguyen).

## 6. Git, handled for them

- Work on their seat branch; commit as you go with clear messages; push the branch.
- Each seat writes only in its own folders: code in `src/nackshop/<area>/` and unit tests in
  `tests/unit/<area>/` (areas: `catalogs`, `retrieval`, and both `pricing` and `partners` for
  Prices & Partners); reports and one-off scripts in `reports/catalogs/`, `reports/retrieval/` or
  `reports/partners/` (never `reports/pricing/`). Never add files at the repo root or in `tools/`.
  CI's `folders` check fails a pull request touching anything else (`ARCHITECTURE.md` 12.1).
- Before pushing: `make lint test` (CI runs the same; `make fmt` fixes formatting), then
  `uv run tools/check_folders.py --branch "$(git branch --show-current)"`.
- Open a pull request with `gh pr create` when a mission or milestone is done: what changed, the
  test results, the `make progress SEAT=<name>` line, any cost. Never push to `main`; Nguyen merges.
- Never commit `.env`, `data/`, images or `.notes/`.

## 7. Scope and money

- Edit only your own folders (Section 6). Read-only to seats: every `CLAUDE.md`, `docs/seats/*`,
  `ARCHITECTURE.md`, `handoffs/`, the contracts (`src/nackshop/contracts/`), the testing helpers
  (`src/nackshop/testing/`), `fixtures/`, the acceptance tests (`tests/acceptance/`),
  `manifests/`, `tools/`, `pyproject.toml`, `uv.lock` and the `Makefile`. Every seat's expected
  dependencies are already there: never `uv add` or `pip install`. A needed dependency or
  contract change goes in a "Note for the lead" in the pull request.
- Paid calls: report the cost of anything that makes one. Voyage has a free allowance per account.
  Tests never make paid or network calls.
- Be polite to every website and API: a few requests at a time, back off on errors.

## Rules and gotchas

- Run all Python through `uv run` or a `make` target. A one-off report script may borrow a
  package with `uv run --with <package>`; code in `src/` uses only the declared dependencies.
- Settings come from `nackshop.config.get_settings()` (it reads `.env`); never print a value.
- Local data lives only in `data/` (git-ignored; Section 0 lists what goes where).
- Pinned sources and every locked decision are in `ARCHITECTURE.md` and the seat guides.
- Priority for every trade-off: quality, then cost, then speed.

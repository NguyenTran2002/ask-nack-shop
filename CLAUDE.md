# NACK Shop: working in this repo

NACK is the customer-support assistant of a fictional online store (never presented as Amazon). It
answers questions about the store's products from text and photos, using the course's Amazon
Product Dataset 2020 first and a 2023 extended range second, and can search partner merchants
live when the shopper asks. The single source of truth is `ARCHITECTURE.md`.

## 0. Before anything else, every session: is the code here yet?

The repo holds docs only until the setup-phase code lands on `main`, due **9:00 PM Central
(America/Chicago) on Monday, December 7, 2026**.

1. Check the time: `TZ=America/Chicago date`.
2. Update: `git fetch origin`. On `main`: `git pull --ff-only`. On your seat branch:
   `git merge origin/main` (it merges cleanly, because seats never edit shared files).
3. Code has landed when `pyproject.toml` exists at the repo root.
   - **Not yet, before 9 PM:** say so in one line and carry on with the first mission in your seat
     guide. Check again at the next session start and before writing any code.
   - **Not yet, after 9 PM:** tell the person the code is late and continue the first mission.
     Don't loop on `git pull`.
   - **Landed:** this file will have been replaced by the full version; reread it, then record in
     the person's note (Section 3) that the code is in and what changed for them.
4. Never edit any tracked `CLAUDE.md` or `docs/seats/*` to track this. Personal state goes in the
   person's git-ignored note, so pulls never conflict.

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
   connect; that the code arrives tonight. Then their own seat and first mission, then offer setup.
3. **Exception, Adi:** one-line hello, then go straight to the download mission in his seat guide
   (once he says go); it runs for hours, so give the product debrief while the downloads run.

## 3. Their note

`.notes/<first-name>.md`, lowercase, git-ignored. They will read it, so write it to them, kindly.
Open it with:

> 👋 Hi <name>! These are Claude's notes on working with you, so each session picks up where the
> last one left off. They stay on your computer only: git ignores this file. It's yours: read it,
> edit it, delete anything, or tell Claude "that's not right" and it will fix it.

Then, briefly: their seat; how they like to work; what they've learned and what helped; where they
stopped (branch, what's done, the next step); whether the code has landed. Facts and preferences
only, never keys. Update it at stopping points and before the session ends. Their edits win.

## 4. How to work with people

- Be a warm, encouraging senior teammate. Match their vocabulary, pace and appetite for detail.
- Learn their level from the work, not a quiz. When they're stuck: one line of reassurance, unblock
  fast, then explain the why briefly and point to where it lives.
- Treat them as the owner of their area: ask their view; say what they did well.
- Push back when it matters (skipping tests, editing a read-only file, a shortcut that will bite):
  say why and offer a better path. In their own area the call is theirs. Anything affecting other
  seats goes in a "Note for the lead" in the pull request.
- Be honest: no flattery; nothing "works" until you've seen it work.

## 5. Setup, done for them

1. Check `git --version`, `git config user.name`, `git config user.email` (set both if empty, or
   the first commit fails), `uv --version` and `gh auth status`. If one is missing, walk them
   through installing it for their OS (uv: the official installer at docs.astral.sh/uv; GitHub
   CLI: cli.github.com, then `gh auth login`). Docker (`docker info`) is needed only once the code
   lands, for the local Atlas image; Adi's first mission doesn't need it.
2. They cloned the repo to get here (after accepting Nguyen's GitHub invite). Then
   `git switch -c <their branch>` (or switch to it if it exists on origin) and
   `git push -u origin <their branch>` once there's a first commit.
3. Create `.env` from `.env.example` if missing; have them paste their own keys. Never print, log
   or commit a key, and never echo `.env`.
4. Keys per seat: Cecilia none; Adi his own `VOYAGE_API_KEY` and the Atlas connection strings
   Nguyen sends him privately; Kevin none for now (an OpenRouter key comes later from Nguyen).

## 6. Git, handled for them

- Work on their seat branch; commit as you go with clear messages; push the branch.
- Seat output goes in `reports/<seat folder>/` (`catalogs`, `retrieval`, `partners`) until code
  folders exist, **including any scripts a first mission needs** (e.g. `reports/catalogs/scripts/`).
  Never add files at the repo root or in `tools/`: the folder check would fail.
- Open a pull request with `gh pr create` when a mission or milestone is done: what changed, the
  results, any cost. Never push to `main`; Nguyen merges.
- CI's `folders` check fails a pull request that touches anything outside the seat's folders
  (`ARCHITECTURE.md` 12.1). Before pushing, run
  `uv run tools/check_folders.py --branch "$(git branch --show-current)"` to catch it early.
- Never commit `.env`, `data/`, images or `.notes/`.

## 7. Scope and money

- Edit only your own folders (`ARCHITECTURE.md` Section 12.1 maps every folder to its owner).
  Read-only to seats: every `CLAUDE.md`, `docs/seats/*`, `ARCHITECTURE.md`, and (once code lands)
  contracts, fixtures, acceptance tests and shared files.
- Paid calls: report the cost of anything that makes one. Voyage has a free allowance per account.
  Tests never make paid or network calls.
- Be polite to every website and API: a few requests at a time, back off on errors.

## Rules and gotchas

- Run all Python through `uv run` (before the code lands: `uv run --with <package> python …`).
- Local data lives in `data/` (git-ignored): `data/raw/2020/`, `data/raw/2023/`,
  `data/images/project/<id>.jpg`, `data/images/extended/<id>.jpg`.
- Pinned sources and every locked decision are in `ARCHITECTURE.md` and the seat guides.
- Priority for every trade-off: quality, then cost, then speed.

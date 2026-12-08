# Flow

*A store where you don't lift a finger.*

NACK is the customer-support assistant of Flow, a fictional online store. Shoppers ask about products by
text or by photo, and NACK answers from the store's catalog: the course's Amazon Product Dataset
2020 first, a 2023 extended range second, both labelled. With the shopper's opt-in it can also
search partner merchants live.

Course: ADSP 32027, Generative AI: Principles & Applications, Final Project
(`docs/Final Project Write-up.pdf`).

## Quick start

You need git, `make`, [uv](https://docs.astral.sh/uv/) and the GitHub CLI (`gh`); on Windows,
work inside WSL. Docker (Engine 25 or newer) only for the local Atlas tests (`make up`,
`make test-atlas`).

```bash
gh repo clone NguyenTran2002/ask-nack-shop   # after accepting the GitHub invite
cd ask-nack-shop
uv sync      # install the exact packages in uv.lock
make test    # every test, offline; a STUB: skip is a seat's unfinished work
make help    # every command
```

Then start Claude Code in this folder and say hi: `CLAUDE.md` tells it how to work with you.

## Where things are

- `ARCHITECTURE.md`: what we build and why; every decision. Start here.
- `CLAUDE.md`: how Claude Code works with each teammate in this repo, and the routine for every
  session.
- `docs/seats/`: one guide per seat: its first mission, then its stubs, tests and commands.
- `handoffs/`: the lead's updates to each seat. Check it after every pull: read the files
  addressed to you or to `everyone` (`handoffs/README.md`; Claude does this at the start of each
  session).
- `src/nackshop/`: the code. `tests/` and `fixtures/`: the tests and their test data.
  `manifests/`: the product lists and the color tables.
- `reports/`: each seat's reports, via pull requests.

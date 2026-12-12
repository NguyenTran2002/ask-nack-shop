# Flow

*The store where you simply ask*

Flow is a fictional online store, and NACK is its assistant. Shoppers ask about products by text or
by photo, and NACK answers from the store's catalog: the course's Amazon Product Dataset 2020
first, a 2023 extended range second. With the shopper's opt-in, NACK can also search
partner merchants live. Flow is not Amazon and does not present itself as Amazon; the dataset is
the source of the products only.

**Live site:** <https://nguyennhattran.com/flow/> (it scales to zero when idle, so the first load
can take a few seconds).

**Write-up:** [`docs/write-up/write-up.pdf`](docs/write-up/write-up.pdf) (source: [`write-up.md`](docs/write-up/write-up.md)).

## Course and team

ADSP 32027, Generative AI: Principles & Applications (University of Chicago), Final Project. The
brief is in [`docs/Final Project Write-up.pdf`](docs/Final%20Project%20Write-up.pdf).

Team NACK Inc.:

| Who | Role |
| --- | --- |
| Nguyen Tran | Lead: the agent, the platform, the UI |
| Cecilia Hua | Catalogs: cleaning and records for both catalogs |
| Aditya (Adi) Singh | Retrieval: embeddings, indexes, Recall@k |
| Kevin Long | Prices and partners: the partner subagent, price comparisons |

## How it works

Every decision is in [`ARCHITECTURE.md`](ARCHITECTURE.md) (decision log F1 to F101, Section 13).

- **An agent loop with tools.** One main agent answers each question, calling store tools
  (`search`, `facets`, `get_products`, `price_stats`, `calculate`, `convert_units`) and checking
  that cited products and quoted numbers come from this turn's tool results. Section 7.1, 7.2.
- **Multimodal retrieval.** Text and photos share one embedding space (`voyage-multimodal-3.5`),
  ranked by Atlas Vector Search; a keyword index serves the facet counts. Section 5.
- **Two catalogs.** All 10,002 products of the 2020 dataset are searched first; 75,000 products
  from the 2023 range are searched only when the first has nothing reasonable. Sections 1, 4.
- **Photos.** An uploaded photo is embedded as a query and never stored; each product has one
  main photo. Sections 4.4, 9.
- **Partner search, on request.** A button the shopper presses starts a subagent that searches
  merchants through Shopify's Global Catalog and returns normalized offers. Section 7.4, 7.5.
- **A simulated cart.** The checkout is a simulation: the agent fills a cart from the
  conversation; no payment is taken. Section 8 and decision F31.
- **A minute with Flow.** On laptops, desktops and iPads, the Start page offers "A minute with
  Flow", Flow's one-minute film, played live in the page; at its end the film hands over to the
  normal Start page. The film's source is a separate, private project, so this repo holds only
  Flow's side of it. Section 8, F101.
- **A first read and a security screen.** Each typed message gets two short parallel calls
  before the main agent runs: a grounding note about the photo and request, and a screen for
  attempts to manipulate the assistant. An attack ends the chat. Section 8, 9; F96, F97.

## Repository layout

| Folder or file | What it holds |
| --- | --- |
| `src/nackshop/` | The Python package: `agent`, `api`, `catalogs`, `retrieval`, `partners`, `pricing`, `enrichment`, `ledger`, `contracts`, `config.py` |
| `web/` | The web UI (Vite, TypeScript) |
| `tests/`, `fixtures/` | Offline tests and the small fixture catalogs they use |
| `manifests/` | Product lists for both catalogs, color tables, and the scripts that built them |
| `reports/` | Each area's evaluations and reports: `agent`, `catalogs`, `partners`, `retrieval` |
| `docs/` | Deploy guide, the course brief, design specs and plans, the write-up |
| `docker/` | Dockerfiles and the Cloud Run deploy script |
| `tools/` | Helper scripts: raw-data and image download, local checks |
| `handoffs/` | Notes between the lead and team members during the build |
| `ARCHITECTURE.md` | What we built and why; the decision log |

`data/` (raw files, images, embeddings) is git-ignored and is created on your machine.

## Running it

### Offline: no accounts needed

You need git, `make` and [uv](https://docs.astral.sh/uv/); on Windows, work inside WSL.

```bash
git clone https://github.com/NguyenTran2002/ask-nack-shop.git
cd ask-nack-shop
uv sync      # install the exact packages in uv.lock
make test    # the Python tests, offline: no network, no paid calls
make help    # every make target
```

The tests run against the fixtures in `fixtures/`. `make lint` runs Ruff; `make test-atlas` runs
the tests that need Docker and a local Atlas; `make web-test` runs the web tests (needs Node).

### The full stack

Running the real assistant needs your own accounts. The variable names are in
[`.env.example`](.env.example); copy it to `.env` (git-ignored) and fill in:

- `MONGO_URI_PROJECT` and `MONGO_URI_EXTENDED`: MongoDB Atlas, one database for the 2020 catalog
  and the app's live data, one for the 2023 range. `make up` starts a local Atlas in Docker.
- `VOYAGE_API_KEY`: Voyage AI, for embeddings.
- `OPENROUTER_API_KEY`: OpenRouter, for the chat model.
- `STATE_SECRET`: any long random string, which signs the conversation state.
- `ANTHROPIC_API_KEY`: only for the end-to-end evaluation judge in `reports/agent/e2e_eval.py`.

Then:

1. Fetch the raw data and photos: `make raw-2020`; photos with
   `uv run tools/fetch_images.py --manifest manifests/project-2020.csv --out data/images/project`.
2. Build each catalog's search index: `make index CATALOG=project-2020` and
   `make index CATALOG=extended-2023` (`DRY_RUN=1` first to check; it calls Voyage and Atlas).
3. Ask from the terminal with `make ask Q="..."`, or run `make api` and `make web-dev`.

Deploying to Cloud Run is described in [`docs/deploy.md`](docs/deploy.md) (`make deploy-check`,
`make deploy-api`, `make deploy-web`).

**The 2023 range's raw records are not distributed with this repo.** They come from the
McAuley Lab's Amazon Reviews 2023 dataset, which is for research use only, so the selected
products' records sit in a private release and `make raw-2023` works only for team members.
What the repo does hold is the list of products, `manifests/extended-2023.csv` (75,000 rows),
and its summary; you can fetch the same records from the public source by those IDs.
See `ARCHITECTURE.md` Section 4.2 and decision F27.

## Documentation map

- [`ARCHITECTURE.md`](ARCHITECTURE.md): the design, contracts and decision log (F1 to F101).
- [`docs/`](docs/): the [deploy guide](docs/deploy.md), and specs and plans under
  [`docs/superpowers/`](docs/superpowers/).
- [`reports/`](reports/): each area's evaluations: retrieval, catalogs, partners, and the agent's
  end-to-end evaluation. Results are reported there, not here.
- [`docs/write-up/`](docs/write-up/): the project write-up (PDF and its Markdown source).

## For teammates

[`CLAUDE.md`](CLAUDE.md) and [`docs/seats/`](docs/seats/) explain how team members work in this
repo with Claude Code.

## How it was built

The code was written with AI coding assistants, mainly Claude Code. The commit trailers record
the model used for each change.

# Retrieval seat (Adi)

Make the catalogs searchable by text and by photo, and prove how well that works. NACK is the
store's assistant for a fictional store (never presented as Amazon). Branch: `adi/retrieval`.
Your output goes in `reports/retrieval/` on your branch, then a pull request to `main`.

The setup-phase code is on `main`. Start with the download below; then "After the first mission"
lists your stubs, your tests and the commands.

## Download first

This seat starts differently from the others: everything you measure depends on the photos. The
download takes minutes (about 4 on Nguyen's machine), so: say a one-line hello, then, **once Adi
says go**, start the download mission below. Offer the short product debrief right after it
starts.

## What you own

- **Embeddings:** `voyage-multimodal-3.5`, text and photos in one shared space.
- **Index builds** into both clusters, from your machine.
- **The retrieval layer:** `search` (text, photo, or both, with filters), `facets` and
  `get_products`.
- **Evaluation:** Recall@1, @5, @10 and MRR, with CLIP as the baseline; the 512 vs 1,024
  dimension decision; scoring Cecilia's field-combination variants.
- **Your test set:** held-out photos, plus a small set of real shopper photos pulled from the 2023
  review file `raw/review_categories/Toys_and_Games.jsonl` at the pinned revision below (about
  7.3 GB; 8.2% of reviews carry shopper photos; use the medium-size image URLs; keep only photos
  of products in our catalogs).
- **The image download** and its numbers.

## Locked decisions

- **One main photo per product,** in both catalogs. Main photo (2020) = the first image URL under
  `/images/I/` that is not a placeholder. Both are excluded: the transparent pixel and Amazon's
  "No image available" picture
  (`https://images-na.ssl-images-amazon.com/images/I/01RmK%2BJ4pJL.jpg`; decision F21). For 2023
  it is the MAIN-variant image (decision F19).
- **Send image bytes, never URLs, to Voyage.** Voyage's URL fetching respects robots.txt, and
  Amazon's image hosts block some AI crawlers.
- **Storage:** Atlas Vector Search with filters, plus an Atlas Search keyword index. A free
  cluster allows 3 search indexes in total, so plan for 2 and keep 1 spare. Vectors are stored
  packed, 8-bit.
- **Dimensions:** 512 or 1,024, decided by your Recall@k numbers. `voyage-multimodal-3.5` accepts
  `output_dimension` (512 works) and `output_dtype: "int8"` natively (checked 2026-12-07), so you
  can store Voyage's own 8-bit vectors instead of quantizing them yourself.
- **Clusters:** `adsp32027_project` and `adsp32027_live` on cluster A; `adsp32027_extended` on
  cluster B. Both are free Atlas clusters in GCP Iowa.
- **Development** uses Atlas's local Docker image, `mongodb/mongodb-atlas-local`, which has the
  same vector and keyword search.
- **Priority:** quality, then cost, then speed.

## First mission: download every main photo, fast and politely

**Deliverable:** `reports/retrieval/download.md` with the numbers, and the 2020 photos on disk.
Done when all reachable 2020 main photos are in `data/images/project/<product_id>.jpg`, checked,
with `checksums.tsv` and `failures.tsv`, and the report recommends a setting for the 2023 run.

**The downloader is in the repo:** `tools/fetch_images.py`, a standalone uv script. The 2020 photo
list is `manifests/project-2020.csv`: 10,001 products, with columns
`product_id,source_row,main_image_url`; 12 of them have no photo. Run it from the repo root:

```bash
uv run tools/fetch_images.py --manifest manifests/project-2020.csv --out data/images/project \
  --concurrency 2 --progress-every 500 --stats-json data/images/project-fetch-stats.json
```

- **Resumable:** run it again to continue; photos already on disk are skipped.
- **Polite:** it backs off, honors `Retry-After`, slows down on errors and stops if errors spike.
- **Writes** `checksums.tsv` and `failures.tsv` in the output folder.
- **Exit status 1** just means some links were dead.
- **On Nguyen's machine** at concurrency 2: about 4 minutes; 9,962 photos, about 35 KB each (about
  0.35 GB); 27 dead links (404); 12 products with no photo; no throttling.
- **It is the lead's** (`tools/` is read-only to seats). Tune it through its options; if it needs a
  code change, describe it in a "Note for the lead" in your pull request.

1. **Check free disk space** against the whole job, about 2.9 GB: about 0.35 GB for the 2020
   photos, and about 2.6 GB estimated for the 75K 2023 photos (not measured at scale yet;
   assumed similar in size).
2. **Run the 2020 download** on your own machine and network, with the command above.
3. **Verify:** the checksums match the files, every file opens as an image, and the counts match
   the numbers above, give or take. A short script under `reports/retrieval/` is fine.
4. **Measure your own setup** at concurrency 2, 4 and 8 on a few hundred photos each (pick a slice
   with `--offset` and `--limit`): throughput, errors and timeouts, bytes per photo, and whether
   anything throttles. Write each trial to its own scratch folder under `data/` (and its own
   `--stats-json`), because photos already on disk are skipped.
5. **Write `reports/retrieval/download.md`** with the numbers and a recommended setting for the
   2023 run (75K photos), then open a pull request.
6. **2023:** when `manifests/extended-2023.csv` lands (possibly overnight), download those photos
   into `data/images/extended/` with the same tool. This goes in a later pull request.

Everything under `data/` is git-ignored. 2023 source (for your shopper test photos):
`McAuley-Lab/Amazon-Reviews-2023` at revision `2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e`
(research use only; never redistribute publicly).

## After the first mission: your code

Every session: `git merge origin/main`, then check `handoffs/` for files addressed to `adi` or
`everyone` not yet in your note's "Handoffs read" list, then `uv sync`, `make test` and
`make progress SEAT=adi` (your acceptance-test counts, plus your entry points still marked
`@stub`; `CLAUDE.md` Section 0). Your tests need Docker (Engine 25 or newer), for the local Atlas
image.

**Your stubs,** in `src/nackshop/retrieval/`. Each raises `NotImplementedError` and carries
`@stub`. Write the real code, then delete the `@stub` line: your acceptance test un-skips and must
pass. Keep the names and signatures; the agent calls them.

- `index.py`: `build_index(records: list[ProductRecord], colors: list[ColorRecord], image_for:
  Callable[[str], bytes | None], embedder: Embedder, db: pymongo.database.Database, *, catalog:
  Catalog, render: Callable[[ProductRecord, ColorRecord | None], str]) -> IndexStats`. Embeds
  each product's document and main photo and loads one catalog, with its indexes, into a
  database. `image_for` returns a product's photo bytes, or `None` when there is none. `render`
  turns a record and its color into the document text: real builds pass Cecilia's
  `render_document` (`nackshop.catalogs.document`; import it, never copy it), and tests pass
  `nackshop.testing.documents.simple_document`, so your tests never wait on the Catalogs seat.
- `search.py`: `AtlasRetriever(dbs: Mapping[Catalog, pymongo.database.Database], embedder:
  Embedder)`, implementing the `Retriever` contract: `search`, `facets` and `get_products`.

**Your acceptance test** (the lead's, read-only):
`tests/acceptance/retrieval/test_index_and_search.py`, marked `atlas`. Run `make up` (local Atlas
on `localhost:27019`), then `make test-atlas`; `make down` stops the container and keeps its data;
`make down-clean` also deletes the data, for a fresh start when the container won't come up
healthy. Without the container the test skips with `NEEDS ATLAS-LOCAL: run make up`; with it, it
skips with `STUB:` until your code is real. **`make test-atlas` exits 0 even when every atlas test
skips,** so a green exit proves nothing: read the skip reasons (`uv run pytest -m atlas -rs`), or
run `make progress SEAT=adi`. It builds each fixture catalog into its own fresh local database
with `FakeEmbedder` and `render=simple_document`, then checks, among other things:

- `IndexStats.products` equals the number of fixture products.
- A text search returns `Hit`s sorted by score, at most `k` of them.
- Every filter rule below holds for every hit; the price and rating sorts follow the sort rules;
  the default filters return only `project-2020`.
- Searching with a fixture product's own indexed text (its document, as the build rendered it) or
  its own photo returns that product first.
- `get_products` returns the records in the order asked and drops unknown IDs.
- Each facet count equals the number of fixture products, under the same filters, that carry that
  value: for `color`, what a `colors=[that value]` filter would match; `category`, `brand` and
  `price_band` count each product once. Facets are checked against the fixture records, never
  against a search.

Searches are checked only for those outcomes (the **Search** rule below); no test counts hits.

Your own unit tests go in `tests/unit/retrieval/`; reports in `reports/retrieval/`.

**Contracts** (read-only), in `src/nackshop/contracts/retrieval.py`: `Embedder`, `Retriever`,
`SearchRequest`, `SearchFilters`, `Sort`, `Hit`, `FacetRequest`, `FacetCount`, `IndexStats`.
Records and colors: `src/nackshop/contracts/products.py` and `colors.py`. The photo cache path:
`image_path(catalog, product_id, data_dir)` in `src/nackshop/contracts/ids.py`. Records read back
from MongoDB carry an `_id` field: drop it before validating as `ProductRecord` or `ColorRecord`.
The contracts forbid unknown fields on purpose; don't loosen them.

**Filter, sort, facet and search rules** (decision F23; `FixtureRetriever` in
`nackshop.testing.retriever` is the reference for filters, sorts and facets, so read its docstring
and code when in doubt; its keyword search is the fake's own, not a model for yours):

- **Filters.** Price filters overlap with a product's price range: `price_max` keeps a product if
  its low price is at most the max; `price_min` keeps it if its high price is at least the min. A
  product with no price fails any price filter. `colors` matches the primary or the secondary
  color. `category_prefix` keeps a product whose category path starts with the given list.
  `age_months` keeps a product whose age range contains it (an open bound is open); a product
  with no age is excluded. `min_rating` excludes products with no rating.
- **Sorts.** `price_asc` and `price_desc` sort by `price.low` (in both directions); `rating` sorts
  best first. Ties go by product ID, and products missing the value (no price, no rating) come
  last.
- **Facets.** A value's count is the number of products in the filtered catalog that carry that
  value: what a filter on that value would match. So `color` counts a product under its primary
  and its secondary color (color counts can add up to more than the products). The single-valued
  facets (`category`, the level right below `category_prefix`; `brand`; `price_band`) count each
  product once, with `unknown` for a missing value (`FixtureRetriever` also counts a product with
  no color as `unknown` in the `color` facet). A price band's count is the number of products in
  that band; you define the bands (`FixtureRetriever`'s are its own).
- **Search.** Whether `search` applies a relevance cutoff, and how text relevance combines with a
  price or rating sort, is your design. The acceptance tests check only that every hit passes the
  filters, the order matches the sort, there are at most `k` hits, and that a product's own
  indexed text or own photo brings it back first.

**Vectors stored as int8 need int8 query vectors.** If you store Voyage's int8 vectors (or
quantize your own), send every query vector as int8 too: a float query against int8 vectors
returns nothing, with no error (confirmed in local Atlas). `FakeEmbedder` returns floats, so an
int8 index has to quantize the test vectors on both sides the same way.
`tests/acceptance/platform/test_atlas_local.py` has a working int8 vector index and query.

**Shared photos.** Some products share a main photo. In 2020, 9,989 products have a photo but
there are only 9,924 distinct main photo URLs; in the 2023 dry run about 15% share one (variants
listed under separate parent IDs). So identical photo vectors will show up, and they matter for
photo Recall@k: decide how to count them, and dedupe or group them in search results. Say what
you chose in your report.

**Fakes and test data** (`nackshop.testing`, files in `fixtures/`, read-only):

- `FakeEmbedder`: no key, no network. Its vectors come from a hash of the text or photo bytes,
  so the same photo always gives the same vector, and photo search is tested for real.
- `simple_document(record, color=None)` in `nackshop.testing.documents`: a fixed test renderer
  (title, category path, colors) to pass as `render` until Cecilia's `render_document` is real.
- `fixture_records(catalog)`, `fixture_colors()`, and `fixture_image(catalog, product_id)`
  (synthetic 64 × 64 photos; no Amazon photos are in git).

The real Voyage embedder is yours to write, against the `Embedder` contract. Tests never call
Voyage.

**Settings:** `nackshop.config.get_settings()` gives `local_mongo_uri` (the local container,
`mongodb://localhost:27019/?directConnection=true`), `mongo_uri_project`, `mongo_uri_extended`,
`voyage_api_key` and `data_dir`. The database names are `DB_PROJECT` and `DB_EXTENDED` in
`nackshop.config`.

**Real data:**

- `manifests/project-2020.csv` is in the repo: the 2020 product list with each main photo URL
  (columns `product_id`, `source_row`, `main_image_url`).
- `manifests/extended-2023.csv` is in the repo (decision F27): the 75,000 selected 2023 products,
  with columns `product_id`, `department`, `rating_number`, `main_image_url` (summary in
  `manifests/extended-2023-summary.json`). So mission step 6, the 2023 photos, can start now.
  `make raw-2023` fetches their raw records into `data/raw/2023/` (needs `gh auth login`).
- The color tables are in the repo (F28): `manifests/colors-project-2020.jsonl` (9,962 rows) and
  `manifests/colors-extended-2023.jsonl` (74,991 rows), one `ColorRecord` per line; they feed the
  color filter. A product with no usable photo (none, or a dead link) has no row: treat it as no
  color. Tests keep using `fixture_colors()`.
- Real records come from Cecilia's `build_project_records` and `build_extended_records`. Until
  they land, work on the fixture catalogs.

**CLIP baseline:** `uv sync --group clip` installs it (open-clip-torch and torch: large, and not
installed in CI). A plain `uv sync` removes it again.

**Order of work:** build the index on the fixture catalogs against local Atlas; implement
`AtlasRetriever` to the contract; set up the Recall@k harness with the CLIP baseline; switch to
the real catalogs as Cecilia's records land. `ARCHITECTURE.md` Sections 5, 6 and 10 have the
index layout, the collections and the evaluation plan.

**Commands:** `make test`, `make progress SEAT=adi`, `make up`, `make test-atlas`, `make down`,
`make down-clean`, `make lint` (and `make fmt` to fix formatting), `make raw-2020`,
`make raw-2023`, `make help`.

## Atlas access

Your database user (read-write on the catalog databases, enough to build indexes) comes from
Nguyen as an encrypted file (`adi.env.enc`), with its passphrase sent separately. You don't need
it for the download mission. To install it:

1. Ask Adi where he saved the file and for the passphrase. Offer him the choice: give the
   passphrase to you, or type it himself into a hidden prompt by running
   `uv run tools/secrets_open.py <path-to>/adi.env.enc` in his own terminal.
2. If he gives it to you, run from the repo root:
   `NACK_SECRET_PASSPHRASE='<passphrase>' uv run tools/secrets_open.py <path-to>/adi.env.enc`.
   It writes `MONGO_URI_PROJECT` and `MONGO_URI_EXTENDED` into `.env`, prints only key names, and
   leaves `.env` readable by Adi only.
3. Check it without printing secrets:
   `uv run tools/check_atlas.py --key MONGO_URI_EXTENDED --db adsp32027_extended --write-test --index-test`
   (and the same with `MONGO_URI_PROJECT` and `adsp32027_project`). It pings, lists his roles, and
   creates then removes a scratch document and a scratch vector index.
4. Only after both checks pass, delete the `.enc` file from wherever he saved it. Never print,
   echo or repeat the connection strings or the passphrase.

The scripts use scrypt plus AES-256-GCM (`tools/secrets_seal.py`, `tools/secrets_open.py`).

## Keys and money

- Your own `VOYAGE_API_KEY`, in `.env`. Every account gets 200M text tokens and 150B pixels free
  for `voyage-multimodal-3.5`. Report what each run used.
- Never print, log or commit keys; never echo `.env`.

## Gotchas

- Run all Python through `uv run`.
- Never commit `data/`, images or `.env`.
- A `STUB:` skip in your acceptance test is unfinished work, not a pass. So is a
  `NEEDS ATLAS-LOCAL` skip: start the container and run it.
- Every `CLAUDE.md`, everything in `docs/seats/`, the contracts, `nackshop.testing`, `fixtures/`,
  `tests/acceptance/` and the shared files (`pyproject.toml`, `uv.lock`, `Makefile`) are read-only
  to you. If something shared looks wrong, or you need a new dependency, add a "Note for the lead"
  to your pull request.

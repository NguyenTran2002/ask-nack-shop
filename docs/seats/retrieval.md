# Retrieval seat (Adi)

Make the catalogs searchable by text and by photo, and prove how well that works. NACK is the
store's assistant for a fictional store (never presented as Amazon). Branch: `adi/retrieval`.
Your output goes in `reports/retrieval/` on your branch, then a pull request to `main`.

**Right now the repo holds docs only.** The setup-phase code (contracts, fixtures, stubs, tests,
`Makefile`, product lists) lands on `main` by 9:00 PM Central tonight (2026-12-07). Your first
mission below needs none of it.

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

- **One main photo per product,** in both catalogs. Main photo = the first image URL that is not
  the transparent-pixel placeholder.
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

## After the code lands

Pull `main` into your branch (`git merge origin/main`). Then: build the index on the fixture
catalog against the local Atlas image, implement the retrieval layer to the contract, set up the
Recall@k harness with the CLIP baseline, then switch to the real catalogs as Cecilia's records
land. `ARCHITECTURE.md` has the contracts, the collections and the evaluation plan.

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
- Once code exists, a skipped acceptance test is unfinished work, not a pass.
- Every `CLAUDE.md` and everything in `docs/seats/` is read-only to you. If something shared looks
  wrong, add a "Note for the lead" to your pull request.

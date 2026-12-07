# Retrieval seat (Adi)

Make the catalogs searchable by text and by photo, and prove how well that works. NACK is the
store's assistant for a fictional store (never presented as Amazon). Branch: `adi/retrieval`.
Your output goes in `reports/retrieval/` on your branch, then a pull request to `main`.

**Right now the repo holds docs only.** The setup-phase code (contracts, fixtures, stubs, tests,
`Makefile`, product lists) lands on `main` by 9:00 PM Central tonight (2026-12-07). Your first
mission below needs none of it.

## Download first

This seat starts differently from the others. The photo download takes hours and everything you
measure depends on it, so: say a one-line hello, then, **once Adi says go**, start the download
mission below. Offer the short product debrief while the downloads run, not before.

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
Done when all reachable 2020 main photos are in `data/images/project/<product_id>.jpg` with a
checksum list, failures are listed, and the report recommends settings for the 2023 run.

1. **Build the 2020 main-photo list** from the raw file (10,002 rows), pinned:
   `https://huggingface.co/datasets/calmgoose/amazon-product-data-2020/resolve/62cbb18b25402f16f351ceae796f71d0010134db/default/train/0000.parquet`
   (sha256 `e35c8d88821860cbd3ddd8108f5f626265f68f475c56134df28f1767c62e4567`; save it as `data/raw/2020/0000.parquet` and check the hash). Product id = the
   ASIN from the `/dp/` part of `Product Url`.
2. **Test concurrency levels** on a few hundred images. Measure throughput, the error and timeout
   rate, any throttling, and bytes per image. Earlier small samples averaged about 35 KB for 2020
   photos and about 18 KB for 2023 "large" photos.
3. **Pick a setting.** Be polite to Amazon's CDN: a few requests at a time, and back off on errors.
4. **Check storage.** Free disk space against the whole job, about 1.7 GB (estimates: about
   0.35 GB for the 10K 2020 photos, about 1.35 GB for the 75K 2023 photos).
5. **Run the full 2020 download,** resumable (skip files already present), with a checksum list.
6. **2023:** its product list arrives with tonight's setup-phase manifest. Then download those
   into `data/images/extended/<product_id>.jpg` the same way.

Open a pull request once steps 1–5 and the report are done; step 6 goes in a later one.

Raw files go in `data/raw/2020/` and `data/raw/2023/`; everything under `data/` is git-ignored.
2023 source: `McAuley-Lab/Amazon-Reviews-2023` at revision
`2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e` (research use only; never redistribute publicly).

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

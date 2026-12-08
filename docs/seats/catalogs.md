# Catalogs seat (Cecilia)

Turn the raw product data into clean product records that everything else reads. NACK is the
store's assistant for a fictional store; its catalog is two Amazon datasets, but the store is
never presented as Amazon. Branch: `cecilia/catalogs`. Your output goes in `reports/catalogs/`
(reports) on your branch, then a pull request to `main`.

The setup-phase code is on `main`. Start with the first mission below; then "After the first
mission" lists your stubs, your tests and the commands.

## What you own

- **The project catalog (2020):** cleaning the raw 2020 data and converting it into product
  records. This is the assignment's own dataset and its first component ("understanding
  multimodal data"), so it is the most graded data work in the project.
- **The extended catalog (2023):** converting the already-selected 2023 products into the same
  records, including their prices.
- **The document builder:** the one shared function that renders a product record as plain text.
  That text is what gets embedded, keyword-indexed and read by the model.
- **The field-combination study, with Adi:** which fields belong in that text. You define the
  variants; his Recall@k harness scores them; you pick the final mix from the numbers.
- **Data-quality counts:** how many products have a price, an age, a category, a main photo.
- **The image cache layout,** shared with Adi: `data/images/project/<product_id>.jpg` and
  `data/images/extended/<product_id>.jpg`, one main photo per product, keyed by ASIN.

## What you do not own

- **Selecting the 2023 products.** Nguyen's setup phase ran the selection once (75K most-rated
  physical products, department quotas) and committed the product list as a manifest,
  `manifests/extended-2023.csv` (decision F27).
- **The color pass.** Nguyen runs it on his own hardware and writes it to a separate table.
- **Embeddings, indexes and search.** That is Adi's seat.
- **Downloading images.** Adi's first mission runs, checks and tunes the lead's photo downloader
  (`tools/fetch_images.py`) and measures the numbers; you only need the image URLs.

## Locked rules

- **Raw files are never modified.** Cleaning reads them and writes new files.
- **Cleaning is mechanical.** No model rewrites listing text. Anything you cannot clean by a
  clear rule stays as written, and the chat model reads it as is.
- **Price fields are fixed by contract:** lowest price, highest price, the raw text, the listing
  year, currency USD. How you get there from the raw text is yours to decide.
- **Main photo (2020)** = the first image URL under `/images/I/` that is not a placeholder. Both
  are excluded: the transparent pixel and Amazon's "No image available" picture
  (`https://images-na.ssl-images-amazon.com/images/I/01RmK%2BJ4pJL.jpg`; decision F21). For 2023
  it is the MAIN-variant image (decision F19).
- **Product id** = the ASIN, taken from the `/dp/` part of `Product Url`.

## Raw sources (pinned)

- **2020:** Hugging Face mirror `calmgoose/amazon-product-data-2020`, pinned Parquet file
  (10,002 rows): `https://huggingface.co/datasets/calmgoose/amazon-product-data-2020/resolve/62cbb18b25402f16f351ceae796f71d0010134db/default/train/0000.parquet`
  (sha256 `e35c8d88821860cbd3ddd8108f5f626265f68f475c56134df28f1767c62e4567`; save it as `data/raw/2020/0000.parquet` and check the hash). The original is Kaggle's "Amazon Product Dataset
  2020" by PromptCloud: cite Kaggle. If you have a Kaggle account, checking that the mirror
  matches the original row for row is a welcome bonus.
- **2023:** `McAuley-Lab/Amazon-Reviews-2023` at revision
  `2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e`, files `raw/meta_categories/meta_<Dept>.jsonl`.
  Research use only; never redistribute it publicly.
- Keep downloads in `data/raw/2020/` and `data/raw/2023/` (git-ignored).

## First mission: the 2020 quirks report

**Deliverable:** `reports/catalogs/2020-quirks.md`. For each quirk: a count, 2-3 real examples,
and a proposed decision (parse it, keep it as text, drop it, or leave it for the model to read).
Done when every column in the raw file has been looked at, every finding below is verified or
corrected, and every quirk has a proposed decision. Then open a pull request.

Earlier measurements to verify, not copy (load with pandas through `uv run`):

| Quirk | What we measured |
| --- | --- |
| Selling Price | 9,510 single prices; 229 ranges ("$74.99 - $249.99"); 107 missing; 156 other: the same price printed twice ("$6.94 $ 6 . 94"), "Total price:", sale plus list price with scraped page CSS; 4 under $1; max $5,332 |
| Age | "Manufacturer recommended age" in Product Specification for 5,972 of 10,002 rows; all parse with 4 simple patterns ("3yearsandup", "4-12years", "36months-15years", ...); spaces often lost |
| Category | Path present for 9,172 (92%); 853 distinct leaf categories; depth 2-7; vague leaves like "Accessories" (208); 830 uncategorized |
| Boilerplate | "Make sure this fits by entering your model number." in 7,357 About Product fields |
| Spec keys | Lost their spaces ("ShippingWeight", "Itemmodelnumber") |
| Images | A transparent-pixel placeholder (a 1x1 GIF named .jpg) in 9,776 rows, always the last URL; Amazon's "No image available" picture as the only image of 12 listings; 25 site graphics under `/images/G/` (size charts); 34,057 product photo URLs under `/images/I/`, all JPEG, at most 500x500 |
| Missing values | Arrive as NaN (float), not empty strings |
| Columns | The pinned Parquet conversion has 15 columns: the 13 empty ones of the original 28 (brand among them) are absent |
| Brand | Licensed franchises (Batman, Kirby, Thor, Ninja Turtles) blur maker and franchise |
| Ids | 10,002 rows but 10,001 unique ASINs: 1 duplicate |
| Mix | About two-thirds of rows are Toys & Games |

Look for quirks beyond this list too: odd characters, very long fields, empty titles, prices in
other currencies, specs that contradict each other.

## After the first mission: your code

Every session: `git merge origin/main`, then check `handoffs/` for files addressed to `cecilia`
or `everyone` not yet in your note's "Handoffs read" list, then `uv sync`, `make test` and
`make progress SEAT=cecilia` (your acceptance-test counts, plus your entry points still marked
`@stub`; `CLAUDE.md` Section 0). Your work needs no Docker and no keys.

**Your stubs,** in `src/nackshop/catalogs/`. Each raises `NotImplementedError` and carries
`@stub`. Write the real code, then delete the `@stub` line: your acceptance tests un-skip and must
pass. Keep the names and signatures; other code calls them.

- `project.py`: `build_project_records(raw: pandas.DataFrame) -> list[ProductRecord]`. The raw
  2020 rows become project records.
- `extended.py`: `build_extended_records(raw: Iterable[dict], manifest: pandas.DataFrame) ->
  list[ProductRecord]`. The selected 2023 raw records become extended records. The manifest's
  `main_image_url` already holds each main photo (decision F19).
- `document.py`: `render_document(record: ProductRecord, color: ColorRecord | None = None,
  fields: Sequence[DocField] = DEFAULT_FIELDS) -> str`. `DocField` names the fields it can
  include (`title`, `category`, `about`, `specs`, `description`, `price`, `age`, `brand`,
  `color`); `DEFAULT_FIELDS = ("title", "category", "about")`. Adi's real index builds use this
  function (his tests use a simple stand-in), so a first version early lets him embed real
  products; the field-combination study settles the final `fields`.

**Your acceptance tests** (the lead's, read-only): `tests/acceptance/catalogs/test_records.py` and
`tests/acceptance/catalogs/test_document.py`. Run them with
`uv run pytest tests/acceptance/catalogs -rs` (`-rs` prints the reason for each skip). Among other
things they check:

- On the 2020 sample: every record validates; one record per product ID; a price range has
  `low < high`; a missing price is `None`; every price has `listed_year == 2020`; no main photo is
  a placeholder; the raw table is left unchanged.
- On the 2023 sample and its manifest: `rating_count` comes from `rating_number`, and
  `listed_year == 2023`.
- `render_document`: the same input always gives the same text; it contains the title, never the
  string `nan`, and changes when `fields` changes.

Your own unit tests go in `tests/unit/catalogs/`; reports, including the data-quality counts, in
`reports/catalogs/`.

**Contracts** (read-only): `ProductRecord`, `Price` and `Age` in
`src/nackshop/contracts/products.py`; `ColorRecord` in `src/nackshop/contracts/colors.py`; ID and
photo helpers in `src/nackshop/contracts/ids.py` (`product_id_from_url`, `main_image_url`,
`split_image_field`, `PLACEHOLDER_IMAGE_URLS`). Use the helpers, so every seat reads IDs and main
photos the same way.

**Test data** (`nackshop.testing`, files in `fixtures/`, read-only): `raw_2020_sample()` (60 raw
2020 rows chosen to cover the quirks), `raw_2023_sample()`, `fixture_manifest(catalog)` and
`fixture_colors()`. `fixture_records(catalog)` are the lead's mechanical test records for the
other seats' tests, not your cleaning (decision F20); your code is what makes the real records.

**Real data:**

- `make raw-2020` downloads the pinned 2020 file to `data/raw/2020/0000.parquet` and checks its
  hash.
- `manifests/project-2020.csv` is in the repo: the 2020 product list with each main photo URL
  (columns `product_id`, `source_row`, `main_image_url`). A handy cross-check for your IDs and
  main photos.
- `manifests/extended-2023.csv` is in the repo (decision F27): the 75,000 selected 2023 products,
  with columns `product_id`, `department`, `rating_number`, `main_image_url` (summary in
  `manifests/extended-2023-summary.json`). `make raw-2023` fetches their raw records, one JSON
  record per line, to `data/raw/2023/extended-2023-raw.jsonl.gz` (about 96 MB, sha256 checked;
  needs `gh auth login`). Your acceptance tests use `raw_2023_sample()` and
  `fixture_manifest("extended-2023")`, so build `build_extended_records` against those first.
- The color tables are in the repo (F28): `manifests/colors-project-2020.jsonl` (9,962 rows) and
  `manifests/colors-extended-2023.jsonl` (74,991 rows), one `ColorRecord` per line. They are what
  `render_document`'s `color` argument takes. A product with no usable photo (none, or a dead link)
  has no row: treat it as no color. Tests keep using `fixture_colors()`.

**Order of work:** turn your quirks decisions into `build_project_records` and get its tests
passing; then `render_document`; then `build_extended_records`. `ARCHITECTURE.md` Section 4.3 has
the record format and how your output feeds Adi's index.

**Commands:** `make test`, `make progress SEAT=cecilia`, `make lint` (and `make fmt` to fix
formatting), `make raw-2020`, `make raw-2023`, `make help`.

## Keys and money

None. Your work makes no paid calls.

## Gotchas

- Run all Python through `uv run`.
- Never commit `data/`, images or `.env`.
- A `STUB:` skip in your acceptance tests is unfinished work, not a pass.
- Every `CLAUDE.md`, everything in `docs/seats/`, the contracts, `nackshop.testing`, `fixtures/`,
  `tests/acceptance/` and the shared files (`pyproject.toml`, `uv.lock`, `Makefile`) are read-only
  to you. If something shared looks wrong, or you need a new dependency, add a "Note for the lead"
  to your pull request.

# Catalogs seat (Cecilia)

Turn the raw product data into clean product records that everything else reads. NACK is the
store's assistant for a fictional store; its catalog is two Amazon datasets, but the store is
never presented as Amazon. Branch: `cecilia/catalogs`. Your output goes in `reports/catalogs/`
(reports) on your branch, then a pull request to `main`.

**Right now the repo holds docs only.** The setup-phase code (contracts, fixtures, stubs, tests,
`Makefile`, product lists) lands on `main` by 9:00 PM Central tonight (2026-12-07). Your first
mission below needs none of it.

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

- **Selecting the 2023 products.** Nguyen's setup phase runs the selection once (75K most-rated
  physical products, department quotas) and commits the product list as a manifest.
- **The color pass.** Nguyen runs it on his own hardware and writes it to a separate table.
- **Embeddings, indexes and search.** That is Adi's seat.
- **Downloading images.** Adi's first mission finds the fastest polite way; you only need the
  image URLs.

## Locked rules

- **Raw files are never modified.** Cleaning reads them and writes new files.
- **Cleaning is mechanical.** No model rewrites listing text. Anything you cannot clean by a
  clear rule stays as written, and the chat model reads it as is.
- **Price fields are fixed by contract:** lowest price, highest price, the raw text, the listing
  year, currency USD. How you get there from the raw text is yours to decide.
- **Main photo** = the first image URL that is not the transparent-pixel placeholder.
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
| Images | Every listing carries a transparent-pixel placeholder URL; 34,094 real image URLs, all JPEG, at most 500x500 |
| Missing values | Arrive as NaN (float), not empty strings |
| Columns | 13 of 28 original columns are empty, brand among them |
| Brand | Licensed franchises (Batman, Kirby, Thor, Ninja Turtles) blur maker and franchise |
| Ids | 10,002 rows but 10,001 unique ASINs: 1 duplicate |
| Mix | About two-thirds of rows are Toys & Games |

Look for quirks beyond this list too: odd characters, very long fields, empty titles, prices in
other currencies, specs that contradict each other.

## After the code lands

Pull `main` into your branch (`git merge origin/main`). Then: turn your decisions into the
cleaning code that writes project records matching the contract, remove the `@stub` markers as
your pieces land (that un-skips your acceptance tests), then convert the 2023 manifest's products
the same way. `ARCHITECTURE.md` has the record format and how your output feeds Adi's index.

## Keys and money

None. Your work makes no paid calls.

## Gotchas

- Run all Python through `uv run`.
- Never commit `data/`, images or `.env`.
- Once code exists, a skipped acceptance test is unfinished work, not a pass.
- Every `CLAUDE.md` and everything in `docs/seats/` is read-only to you. If something shared looks
  wrong, add a "Note for the lead" to your pull request.

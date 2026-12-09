# NACK Shop: Architecture

Version 0.1, December 7, 2026. Owner: Nguyen (lead). Working names: repo `ask-nack-shop`, assistant "NACK"; both may be renamed.

This is the single source of truth for what we build and why: scenario, data, retrieval, agents, storage, ownership and every decision. Requirements come from the course brief (`docs/Final Project Write-up.pdf`). A locked decision changes only through the decision log (Section 13).

**Status:** decisions are locked. The setup-phase code landed on `main` on December 7, 2026: package and tooling, contracts, fixtures and fakes, each seat's stubs and acceptance tests, the local Atlas stack, the 2020 product list and the 2023 product list (F27). The color tables for both catalogs followed on December 7 and 8 (Section 4.5, F28). Each seat starts with its first mission (`docs/seats/`), then fills in its stubs.

**Contents:** 1. Scenario and deliverables · 2. Principles · 3. System overview · 4. Data · 5. Retrieval · 6. Storage · 7. Agents and tools · 8. API and UI · 9. Guardrails and money · 10. Evaluation · 11. Team and seats · 12. Process · 13. Decision log · 14. Open items

---

## 1. Scenario and deliverables

**Scenario.** NACK is the customer-support assistant of Flow, a fictional online store (F30; never presented as Amazon). Shoppers ask about the store's products by text or by uploading a photo: features, specs, compatibility, "what is this?", "show me a picture", "compare these two", "is this a good price?". The brief's payoff: faster, accurate answers and less load on human support agents.

**The store's catalog** is two Amazon datasets:
- **Project catalog:** 100% of the course's Amazon Product Dataset 2020. Always searched first. This is the assignment.
- **Extended range:** 75K of the most-rated physical products from Amazon Reviews 2023. Searched only when the project catalog has nothing reasonable; labelled wherever it appears.

**Beyond the store (opt-in by the shopper):** a "search our partner merchants" button starts a partner subagent that searches live across merchants through Shopify's Global Catalog (Section 7.4). The store assistant itself never leaves the store unless the shopper turns this on.

**Brief requirements and how we meet them:**

| Brief | Ours |
|---|---|
| Data: Amazon Product Dataset 2020; define the best attribute combination; consistency and quality | All 10,002 products; a measured field-combination study; mechanical cleaning plus a model color pass (Section 4) |
| CLIP embeddings for text and images in a vector database | voyage-multimodal-3.5 (one space for text and photos), with CLIP as the measured baseline; Atlas Vector Search (Section 5) |
| Retrieval accuracy; Recall@1, @5, @10 | On the project catalog, text and photo queries, CLIP vs Voyage (Section 10) |
| Open-source LLM; zero-, few-, multi-shot prompting | Qwen 4 35B-A3B (open weights, Apache 2.0); few-shot where measured to help (Section 7.6) |
| Conversational interface for text and image queries | Agentic RAG with tools, streaming steps, citations |
| Streamlit UI | A custom UI, by choice: streaming steps, the partner slide-over and replays go beyond Streamlit |
| Documentation, research report, metrics | Later; this document and the decision log seed them |

## 2. Principles

1. **Quality, then cost, then speed.** Every trade-off is decided in that order.
2. **No paid data or vector services.** Free tiers only (Atlas free clusters, Voyage free allowance). Model calls cost real but small money and all go in the ledger.
3. **Facts come from records.** Prices, specs and product facts come only from catalog or partner records, cited and checked in code. The model never rewrites listing text and never invents a number.
4. **Scope is visible.** Every source carries its level: project catalog, extended range, or partner (live). The UI and the answer both say so.
5. **Everyone works independently.** After the setup phase, no seat waits on another; seams are contracts, fixtures and stubs.
6. **The model fills only what the data lacks.** One model-derived attribute: color. Everything else is parsed mechanically.

## 3. System overview

```text
OFFLINE
  raw 2020 (pinned) ──► Catalogs seat: clean ──► project records ─┐
  raw 2023 (pinned) ──► setup phase: select 75K ──► Catalogs seat: convert ──► extended records ─┤
  main photos (one per product) ──► local cache data/images/ ─────┤
  Roar (local GPU) color pass ──► color table (model-derived) ────┤
                                                                   ▼
                          Retrieval seat: embed (Voyage) + load Atlas + build indexes
RUNTIME
  UI ──SSE──► API ──► main agent (Qwen 4 via OpenRouter, ZDR)
                        ├─ store tools: search, facets, get_products, price_stats, calculate, convert_units
                        └─ ask_partners (only after the shopper's first partner click)
                                    └─► partner subagent ──► Shopify Global Catalog (MCP)
                                                         └─► Frankfurter reference rates (keyless;
                                                             approximate USD comparisons, F37)
  API ──► Atlas: cluster A (project catalog, live data), cluster B (extended range)
  every paid call ──► cost ledger
```

## 4. Data

### 4.1 Project catalog (2020)

- **Source (pinned):** Hugging Face mirror `calmgoose/amazon-product-data-2020`, Parquet file at the convert branch's commit `62cbb18b25402f16f351ceae796f71d0010134db` (`https://huggingface.co/datasets/calmgoose/amazon-product-data-2020/resolve/62cbb18b25402f16f351ceae796f71d0010134db/default/train/0000.parquet`, sha256 `e35c8d88821860cbd3ddd8108f5f626265f68f475c56134df28f1767c62e4567`, 10,002 rows). The original is Kaggle's "Amazon Product Dataset 2020" (PromptCloud); cite Kaggle.
- **Measured facts** (December 7, 2026): the pinned Parquet conversion has 15 columns (the 13 empty columns of the original 28, brand among them, are absent from it). ASIN from the product URL for every row: 10,002 rows, 10,001 unique (duplicate `B07Y45KHTS`, rows 4218 and 9421; the product list keeps the first). Two-thirds Toys & Games. Category path for 92% (853 leaf categories). Manufacturer recommended age for 60%, all parseable with four simple patterns. Prices: 9,510 single, 229 ranges, 107 missing, 156 messy. The placeholder pixel (a 1 × 1 GIF named .jpg) is in 9,776 rows, always the last image URL. Besides the pixel: 34,057 product photo URLs under `/images/I/`, all JPEG at most 500 × 500; 25 site graphics under `/images/G/` (Merch size charts); and the 12 "No image available" pictures (F21). Boilerplate "Make sure this fits…" in 7,357 rows. Spec keys often lost their spaces. Missing values arrive as NaN. None of the brief's example products (KitchenAid, AirPods, Echo Dot, Fitbit, Galaxy S21, Nest Mini) is in this dataset.
- **Cleaning is the Catalogs seat's,** mechanical only, starting from its quirks report. The raw file is never modified.

### 4.2 Extended range (2023)

- **Source (pinned):** `McAuley-Lab/Amazon-Reviews-2023` at revision `2b6d039ed471f2ba5fd2acb718bf33b0a7e5598e`, item metadata (`raw/meta_categories/`). Research use; never redistributed publicly.
- **Selection (run once in the setup phase, deterministic):** physical-goods departments only (no books, media, software, gift cards, "Unknown"); must have a title, a photo and a price; skip any product whose ASIN is in the 2020 catalog (at least 3,447 overlap in Toys alone); rank by rating count within each department, ties by product ID; quotas proportional to each department's count of products with 1,000+ ratings, capped at 15% per department, floor 500. **Size: 75,000.**
- **Output (selected December 7, F27):** the committed manifest `manifests/extended-2023.csv` (75,000 rows from 23 departments; columns `product_id`, `department`, `rating_number`, `main_image_url`), its summary `manifests/extended-2023-summary.json` (rules, per-department counts, checksums), and the selected products' raw records as the asset `extended-2023-raw.jsonl.gz` (about 96 MB) of the private release `data-2023-v1`, never in git history. `make raw-2023` fetches it into `data/raw/2023/` and checks its sha256 (needs `gh`). The list changes only through a decision-log entry.
- **Conversion to records is the Catalogs seat's.**

### 4.3 Product record and document (contracts, final shapes in the setup phase)

- **Record:** `id` (ASIN), `catalog` (`project-2020` or `extended-2023`), `title`, `category_path` (list), `price` (`low`, `high`, `raw`, `listed_year`, USD; a single price has `low == high`), `age` (`min_months`, `max_months`, `raw`; when stated), `brand` (2023 `store`; empty for 2020), `rating` and `rating_count` (2023 only), `about`, `specs` (verbatim text), `description`, `main_image_url`, `source_url` (2020's verbatim product URL; empty for 2023, F29), `extras` (anything else, named).
- **Model-derived table, separate:** `product_id`, `color_primary`, `color_secondary`, `model`, `prompt_version`, `created_at`. Never written over source fields; labelled wherever shown ("judged by a model from the photo").
- **Document:** the plain text one shared function renders from a record. It is what gets embedded, keyword-indexed and read by the model. Which fields go in is decided by the field-combination study (Section 10).
- **Prices:** always shown with their listing year ("$99.95, 2020 listing"). No inflation adjustment. Price filtering and sorting are database queries; the model only quotes.

### 4.4 Images

- **One main photo per product,** both catalogs, for embeddings and the color pass. Measured on the color pass: main-only answers were steadier than two photos and 40% faster.
- **Main photo, 2020** (as implemented in `manifests/build_project_2020.py`): the first image URL under `/images/I/` that is not a placeholder. Placeholders are the transparent pixel and Amazon's "No image available" picture (`https://images-na.ssl-images-amazon.com/images/I/01RmK%2BJ4pJL.jpg`, the only image of 12 listings; F21). 12 products have no photo, and 27 have a dead main photo (404 on the full download of December 7; 22 of them T-shirt listings), so 9,962 of 10,001 have a usable photo. **2023:** the MAIN-variant image, else the first, `large` size (F19); its URL is the `main_image_url` column of `manifests/extended-2023.csv`.
- **Local cache, git-ignored:** `data/images/project/<id>.jpg`, `data/images/extended/<id>.jpg`. About 85K images, about 2.2 GB, both measured on the full downloads of December 7: 2020 about 0.35 GB (9,962 photos, about 35 KB each); 2023 1.9 GB (74,991 of 75,000 saved, about 25 KB each; 9 dead links (404); 27 non-JPEG images converted to JPEG; 50 minutes at concurrency 2, no throttling or retries). Sent as bytes, never as URLs (Voyage's fetcher respects robots.txt and Amazon blocks some AI crawlers).
- **Download:** `tools/fetch_images.py` (the lead's, F25; polite, resumable), reading `manifests/project-2020.csv` or `manifests/extended-2023.csv`. The Retrieval seat's first mission runs it, checks the result, measures the numbers and recommends a setting for the 2023 run. A shared bucket comes later only if downloading proves painful.
- **Shopper test photos:** about 1,000 real shopper photos from the 2023 review file `raw/review_categories/Toys_and_Games.jsonl` (same pinned revision; medium size; only products in our catalogs), eval only, never shown as facts.

### 4.5 Color pass (Nguyen, on Roar)

- Roar's local server (OpenAI-compatible, LAN only, two request slots; today `gemma-4-26b`; the model is stamped on every value, so a later re-run with another model is comparable).
- **Settings measured on 30 products:** thinking off, main photo only, two workers: 0.61 s per product (2020 catalog in under 2 hours). Strict JSON schema with fixed lists and `null` for "can't tell": 30/30 valid.
- **Output:** primary color plus an optional secondary color from a fixed list (black, white, gray, silver, red, pink, orange, yellow, gold, green, blue, purple, brown, beige, clear, multicolor), zero-shot, from the photo alone. The number of products per run is a knob.
- **Few-shot lost to zero-shot** on the first 40-product check (worked examples for two-tone, sets, patterns and packaging vs product: 62.5% primary agreement against 67.5%, and slower), so the examples were dropped (Section 7.6).
- **Measured December 7 (model-checked agreement, not human truth):** on 40 fresh products with two independent blind references, which agree with each other on 92.5% of primary colors, thinking off reaches about 60% agreement on the primary color, with the v1 and v2 prompts alike (about 0.55 s per product); thinking on reaches about 70–75%, at about 3.1 s per product.
- **The runs (December 7 and 8):** prompt v1, zero-shot, thinking off (F18), rows stamped `colors-v1-zero-shot`. The 2020 catalog: 9,962 products in under 2 hours. The 2023 range: 74,991 products in 11.5 hours (0.55 s per product), every answer valid JSON, none failed. A product with no usable photo has no row: 39 in 2020 (12 without a photo, 27 dead links), 9 in 2023 (dead links). These are the final colors (F28); a thinking-on re-run is optional, if time allows (Section 14).
- **Checked** by subagents on 30–50 products; reported as model-checked agreement, never as human-verified accuracy.
- **Committed** at `manifests/colors-project-2020.jsonl` and `manifests/colors-extended-2023.jsonl`, one row per product, with the model and prompt version on every row (F18).

## 5. Retrieval (Retrieval seat)

- **Embeddings:** `voyage-multimodal-3.5`, one space for text and photos. Per product: one document vector and one main-photo vector. 512 or 1,024 dimensions (decided by Recall@k), packed 8-bit. Free allowance per account: 200M text tokens and 150B pixels; a full build uses a small fraction.
- **Query time:** text questions embed as queries; a shopper's photo embeds as an image. Keyword search (Atlas Search) handles names and model numbers.
- **Index layout per cluster:** one products collection and one vectors collection (filter fields copied onto vectors: catalog, category levels, price low/high, color, age, rating). One vector index with filters plus one keyword index: 2 of the free tier's 3 slots.
- **Retrieval layer (the agent's store tools):** `search` (text and/or photo, filters, sort by relevance, price or rating), `facets` (counts by category, color, brand, price band, for a filter), `get_products` (full records by ID). Filter, sort and facet rules: F23.
- **Baseline:** CLIP (local, free) in every Recall@k table.

## 6. Storage

| Cluster | Account | Holds | Databases |
|---|---|---|---|
| A ("Misc", GCP Iowa, free) | nguyennhattran.ssm | project catalog, live data (conversations, traces, ledger) | `adsp32027_project`, `adsp32027_live` |
| B ("Misc", GCP Iowa, free) | ntran (thrivescholars) | extended range | `adsp32027_extended` |

- **Free-tier limits** (checked in MongoDB's docs): 512 MB, 3 search indexes, 100 operations per second, 10 GB out per week, paused after 30 days with no connections. Our ceiling: 350 MB per cluster.
- **Sizes (estimated):** project catalog about 45–70 MB; extended range at 75K products about 330 MB at 1,024 dimensions.
- **Users, scoped per database:** an API user (read the catalogs, read-write `adsp32027_live`); Adi (read-write on the catalog databases on both clusters, enough to build search indexes). Names: cluster A `adsp-api-project` and `adsp-adi-project`; cluster B `adsp-api` and `adsp-adi`. Passwords travel only as sealed files (`tools/secrets_seal.py`). Network access 0.0.0.0/0 with strong passwords (Cloud Run has no fixed IP).
- **Development:** Atlas's local Docker image `mongodb/mongodb-atlas-local` (same vector and keyword search), so nobody needs the shared clusters to develop.
- **Never touched:** the "Personal" cluster other projects depend on.

## 7. Agents and tools

### 7.1 Main agent

- **Model:** `qwen/qwen4-35b-a3b` on OpenRouter (open weights; text, image and video input; tool calling). ZDR providers only, a hand-picked fast set, measured before locking.
- **Two complete system prompts,** built from shared sections:
  - **Partners off** (until the first click): knows the whole system, knows partner search exists and only the shopper's button starts it; may suggest the button when it would genuinely help, and emits a structured `suggest_partners` signal for the UI.
  - **Partners on** (after the first click): has `ask_partners`, calls it only when the shopper's message asks for partners, never suggests the button again, and knows partners were turned on mid-conversation.
- **Tools:** `search`, `facets`, `get_products`, `price_stats`, `calculate`, `convert_units` (plus `ask_partners` when on). A system guide sits in the prompt so NACK can explain how to use the product. No general code execution.
- **Order rule (code):** the extended range is searched only after the project catalog in an earlier step of the turn.
- **Checks (code):** citations by product ID must come from this turn's tool results; any price or computed number in the answer must match a record or a tool result.
- **Products nobody carries:** "we don't carry that", the closest items we do, and (partners off) the button suggestion.

### 7.2 Arithmetic

Common math lives inside data tools (filters, sorts, `price_stats`). `calculate` (totals, discounts, percentages, min, median, mean) and `convert_units` cover the rest. Any number not copied from a record must come from a tool.

### 7.3 Comparables judge (shared; Prices & Partners seat)

One focused model call with forced JSON over at most 50 candidates, labelling each: same product (new), same product (used or refurbished), same product in a bundle, comparable alternative, different model, accessory, not comparable, unclear; a few words of reason each. Conversation context may shape what "comparable" means (needs, constraints), never prices. Code computes count, lowest, median and highest; refuses below 3; never mixes new and used, nor one listing year with another (F22). The model's reply shape is pinned by the tests (F26). Used by the store's `price_stats` and by the partner subagent. Its output stays out of the conversation history; only the computed numbers and the kept list come back.

### 7.4 Partner merchants subagent (Prices & Partners seat)

- **Trigger:** the shopper's first click on the always-present partner button turns partners on for that conversation (new conversations start off). After that, the main agent may also call it through `ask_partners`. The UI slides over to the partner panel either way.
- **Runs automatically** on the conversation and the question (and the shopper's photo, if any; the button says photos go to Shopify). Opens by stating what it understood it searched for. Its own loop and tools: Shopify Global Catalog over MCP (`search_catalog`, `lookup_catalog`, `get_product`; text, image similarity, filters, offers grouped by universal product). Needs our hosted agent profile; no API key. The tests script its model replies in a fixed shape (F26).
- **Report, two layers:** the normalized partner records the shopper saw (our own format, never raw MCP JSON) and its free-text response. Both go back into the main thread's history in compact form, signed by the server and verified on the next request.
- **Limits:** capped steps and Shopify calls per run, at most 50 listings per model call, a timeout, a cap on runs per session; every model call in the ledger.
- **Guardrails:** merchant text is untrusted data; no buyer IP or location is ever sent; no checkout; fields Shopify marks "Inferred" are labelled.

### 7.5 Price questions

"Is this a good price?" with partners off: `price_stats` on our own catalogs (comparables judge over similar products; one listing year per result, F22), then the main agent may suggest partners. The 2020-to-2023 change for the same item is not a `price_stats` result: the agent reads both records with `get_products` and computes the change with `calculate`. With partners on: the partner subagent adds today's offers.

### 7.6 Prompting technique

Few-shot by default for fixed-answer and fixed-format tasks: color pass, comparables judge, partner-trigger decisions, search-query writing, the partner report format. Zero-shot or a written procedure for the main agent's answers (examples anchor voice and can leak example products), the partner subagent's exploration, and the evaluation judge. Examples never come from the scored evaluation questions; each example set stays only if it beats its zero-shot version. The color pass's examples lost on December 7, so it runs zero-shot (Section 4.5). The comparables judge's examples did not beat its zero-shot procedure on December 9, so it runs zero-shot too (F43).

## 8. API and UI

- **API:** FastAPI, server-sent events, stateless (the client sends the history each turn). Conversation state (partner flag, partner reports) is signed by the server. Photo uploads are sized-limited and never stored (traces keep a hash).
- **UI:** Nguyen's alone. A custom web UI for Flow (F30) in the Washi paper look, with a simulated cart and checkout (F31, F34); design in `docs/superpowers/specs/2026-12-08-flow-ui-design.md`. Product photos load on demand from `main_image_url`; catalog products never link out (F1); partner offers link to their merchant.
- **Deploy:** Cloud Run, like Ask NACK, on Nguyen's professional GCP account.

## 9. Guardrails and money

- **Cost ledger:** one entry per paid call (OpenRouter chat and judge calls; Voyage embeddings, priced at $0 inside the free allowance but recorded; Roar calls recorded at $0): time, who, purpose, provider, model, request ID, tokens or pixels, cost as charged where the provider reports it. Stored in `adsp32027_live`.
- **Spend caps and rate limits** as in Ask NACK, plus message, history and photo size limits (values in F33; every limit is a setting in `nackshop.config`).
- **PII:** emails and phone numbers redacted before logging; uploaded photos never stored.

## 10. Evaluation

- **Retrieval (Retrieval seat):** Recall@1, @5, @10 and MRR on the project catalog, separately for text and photo queries (held-out photos and real shopper photos), CLIP vs Voyage, 512 vs 1,024 dimensions, and the field-combination study (title only, then adding category, bullets, specs, photo).
- **Data quality (Catalogs seat):** parse rates and coverage counts per field.
- **Model checks:** color pass and comparables judge, spot-checked by subagents, reported as model-checked.
- **Partners (Prices & Partners seat):** partner probes; over- and under-suggesting with partners off; false triggers with partners on.
- **End to end (Nguyen):** answer relevance by a judge (rubric, reason before verdict, sources provided), price exactness, few-shot vs zero-shot comparisons.
- **Disclosure:** the report lists every AI tool and model version used, as the syllabus requires.

## 11. Team and seats

| Seat | Owns | First mission (no code needed) |
|---|---|---|
| **Cecilia, Catalogs** (`docs/seats/catalogs.md`) | Both catalogs end to end: 2020 cleaning and records, converting the selected 2023 products, the shared document builder, the field-combination study (with Adi), data-quality counts | The 2020 quirks report |
| **Adi, Retrieval** (`docs/seats/retrieval.md`) | Embeddings, index builds on both clusters, the retrieval layer, Recall@k with the CLIP baseline, the dimension decision, his test set, running the image download (the tool is the lead's, F25) | Run, check and tune the lead's photo downloader (`tools/fetch_images.py`); measure the numbers; recommend a setting for 2023 |
| **Kevin, Prices & Partners** (`docs/seats/prices-and-partners.md`) | The partner subagent, partner records, the comparables judge, `price_stats`, their evals | Explore Shopify's Global Catalog and report |
| **Nguyen, Agent & Platform** | The setup phase, the color pass, the main agent, `calculate` and `convert_units`, the API, the ledger, the UI, deploys, the end-to-end eval | The setup phase |

Only two late handoffs, neither blocking a start: Cecilia's real catalogs replace Adi's fixtures; the field study needs both of them.

## 12. Process (Ask NACK's conventions)

### 12.1 Folders and ownership

Everyone works in their own folders. The names below are locked so nobody's work collides.

```text
ask-nack-shop/
├── ARCHITECTURE.md · CLAUDE.md · README.md        Nguyen (read-only to seats)
├── pyproject.toml · uv.lock · Makefile · .github/  Nguyen (shared files; read-only to seats)
├── docs/                                          Nguyen; docs/seats/* read-only to seats
├── handoffs/                                      Nguyen (lead-to-seat updates, checked after every pull); read-only to seats
├── manifests/                                     Nguyen (2020 and 2023 product lists, the color table)
├── fixtures/                                      Nguyen (test data, synthetic photos); read-only to seats
├── tools/                                         Nguyen (photo downloader, raw fetch, progress, checks, secrets); read-only to seats
├── src/nackshop/
│   ├── contracts/  testing/                       Nguyen (contracts, fakes); read-only to seats
│   ├── catalogs/                                  Cecilia (cleaning, conversion, document builder)
│   ├── retrieval/                                 Adi (embeddings, index builds, search, Recall@k)
│   ├── partners/                                  Kevin (Shopify client, partner subagent)
│   ├── pricing/                                   Kevin (comparables judge, price_stats)
│   ├── enrichment/                                Nguyen (color pass)
│   └── agent/  api/  ledger/                      Nguyen
├── web/                                           Nguyen (the UI)
├── tests/acceptance/<area>/                       Nguyen; read-only to seats
├── tests/acceptance/platform/                     Nguyen (platform tests: the local Atlas smoke test)
├── tests/unit/<area>/                             the area's owner
├── reports/catalogs/ · retrieval/ · partners/     Cecilia · Adi · Kevin
└── data/                                          local only, git-ignored (raw files, images, outputs)
```

- A seat edits only its own folders (code, unit tests, reports) on its own branch. A needed change
  anywhere else (including a new dependency) goes in a "Note for the lead" in the pull request.
- **CI enforces it:** `tools/check_folders.py` (workflow `folders`) fails any pull request from a
  `cecilia/`, `adi/` or `kevin/` branch that touches a file outside that seat's folders, and any
  branch not named after a seat. The setup phase pre-adds each seat's expected dependencies.
- Shared helpers a seat needs from another area go through the contracts, never by importing
  another seat's internals.

### 12.2 Working together

- One repo, private on GitHub. Nguyen works on `main`. Each seat works on its own branch and opens pull requests to `main`; Nguyen merges.
- Contracts, fixtures, acceptance tests, every `CLAUDE.md` and `docs/seats/*` are read-only to seats. A problem there goes in a "Note for the lead" in the pull request.
- Each teammate's Claude keeps a git-ignored note in `.notes/<first-name>.md`.
- Lead-to-seat updates arrive as files in `handoffs/` (`YYYY-MM-DD-<who>.md` or `YYYY-MM-DD-<who>-<topic>.md`; `who` is `cecilia`, `adi`, `kevin` or `everyone`), written by Nguyen and read-only to seats. Each teammate's Claude checks the folder after every pull and records what it has acted on in the note.
- Acceptance tests per seat skip while their target is a stub; a skip is unfinished work, not a pass.
- Tests never make network or paid calls. Run all Python through `uv run`.
- Never commit `.env`, `data/`, images or keys.

## 13. Decision log

All dated December 7, 2026, unless an entry says otherwise.

| ID | Decision | Why |
|---|---|---|
| F1 | Scenario: the support assistant of a fictional store whose catalog is the course dataset plus a 2023 extended range | What the brief describes; avoids presenting as Amazon |
| F2 | Project catalog = all 10,002 products of the 2020 dataset, always searched first | The assignment |
| F3 | Extended range = 75K most-rated 2023 physical products, department quotas, selected once in the setup phase, manifest committed | The brief's own examples are not in the 2020 data; a fixed list lets every seat start at once |
| F4 | Reviews dropped from stored data; real shopper photos kept as an eval-only file | Storage; reviews are not in the assignment's data |
| F5 | Typed product record plus one shared document builder; mechanical cleaning; raw files untouched | Filters need typed fields; one renderer keeps scores comparable across catalogs |
| F6 | One model-derived attribute: color (primary plus optional secondary), on the project catalog first, labelled | The only fact neither dataset has that a photo shows reliably; less model extraction, more trust |
| F7 | One main photo per product, both catalogs, embeddings and color pass | Steadier and faster in the test; smaller downloads; more room for larger vectors |
| F8 | Chat model `qwen/qwen4-35b-a3b` on OpenRouter, ZDR providers only | Open weights, reads images, tool calling, cheap |
| F9 | Embeddings `voyage-multimodal-3.5`, one space; CLIP as the baseline | Same vendor and setup as Ask NACK; free allowance; CLIP kept for the brief's comparison |
| F10 | Two new free Atlas clusters in GCP Iowa: A for the project catalog and live data, B for the extended range; databases `adsp32027_*`; search inside Atlas; vectors packed 8-bit; Personal untouched | Free; same region as Cloud Run; storage limits |
| F11 | Store tools are fixed and typed (`search`, `facets`, `get_products`, `price_stats`, `calculate`, `convert_units`); no SQL or code execution | Rules, citations and tests stay enforceable |
| F12 | Partner search: opt-in by the shopper's first click; then `ask_partners` and a second system prompt; an automatic partner subagent over Shopify's Global Catalog MCP; signed two-layer reports | Keeps the store scenario; consent is structural; seamless conversation after opt-in |
| F13 | Comparables judge: the model labels, code computes; shared by `price_stats` and the partner subagent | Models judge sameness well and arithmetic badly |
| F14 | Few-shot by default; zero-shot for the main agent's answers, the partner subagent's exploration and the judge | Measured quality, not a technique showcase |
| F15 | HyDE skipped | Modern embedders reduce its benefit; not worth the complexity |
| F16 | Quality, then cost, then speed | The lead's rule |
| F17 | Seats: Cecilia Catalogs, Adi Retrieval, Kevin Prices & Partners, Nguyen Agent & Platform; the UI is Nguyen's alone | Coherent areas; nothing core depends on the newest seat |
| F18 | Color pass tonight on Roar with `gemma-4-26b`, thinking off, main photo, two workers; the table is committed at `manifests/colors-project-2020.jsonl` (model and prompt version on every row) | The settings measured on 30 products (Section 4.5); the stamped model and prompt version keep a later re-run comparable |
| F19 | 2023 selection details: excluded departments Books, CDs_and_Vinyl, Digital_Music, Gift_Cards, Kindle_Store, Magazine_Subscriptions, Movies_and_TV, Software, Subscription_Boxes, Video_Games, Unknown. Main photo = the MAIN-variant image (else the first), `large` size. The 1,000+ weights count eligible products only. Duplicates across departments are kept in the alphabetically first department | Pins what Section 4.2 left open, so the selection is reproducible |
| F20 | Fixtures are the lead's; fixture images are synthetic (no Amazon photos in git); fixture records are mechanical test data, not the Catalogs seat's cleaning | Every seat can test from the start without waiting on another (Principle 5); Amazon's photos stay out of the repo |
| F21 | Main photo excludes Amazon's "No image available" picture as well as the transparent pixel | It is the only image of 12 unrelated listings; embedding it or reading a color from it would be noise |
| F22 | `Listing` and `PriceStats` carry `listed_year`: 2020 or 2023 for our catalogs, None for a partner's live price. A `PriceStats` never mixes listing years, nor new with used; when the comparables span both catalogs, `price_stats` prefers the target product's catalog year. The 2020-to-2023 change for one product comes from `get_products` plus `calculate`, not from `price_stats` (Section 7.5) | Prices are shown with their listing year and never adjusted for inflation (4.3), so prices from two years can't share one statistic |
| F23 | Store search rules; `FixtureRetriever` is the reference for filters, sorts and facets, and the real retriever follows it. **Filters:** price ranges match by overlap (`price_max` keeps `price.low <= price_max`; `price_min` keeps `price.high >= price_min`); a product with no price fails any price filter; `colors` matches the primary or the secondary color; `category_prefix`: the category path starts with the list; `age_months` lies within the age range (an open bound is open; a product with no age is excluded); `min_rating` excludes unrated products. **Sorts:** `price_asc` and `price_desc` by `price.low`, `rating` best first; ties by product ID; missing values last. **Facets:** a value's count is the number of products in the filtered catalog that carry that value, which is what a filter on that value would match (color counts a product under its primary and its secondary color); the single-valued facets (category, brand, price band) count each product once, with "unknown" for a missing value; a price band's count is the number of products in that band, and the Retrieval seat defines the bands. **Search:** whether `search` applies a relevance cutoff, and how text relevance combines with a price or rating sort, is the Retrieval seat's design; the acceptance tests check only that every hit passes the filters, the order matches the sort, there are at most `k` hits, and a product's own indexed text or own photo brings it back first | A facet count describes the filtered catalog, not one search's results, so it stays exact whatever ranking the seat designs; a fixed order keeps tests and answers reproducible; one written rule keeps the fake and the real retriever in step; the tests check outcomes, so the search design stays the seat's |
| F24 | `handoffs/` carries the lead's updates to seats: one file each, `YYYY-MM-DD-<who>.md` or `YYYY-MM-DD-<who>-<topic>.md` (`who`: `cecilia`, `adi`, `kevin` or `everyone`); each teammate's Claude checks it after every pull and lists what it acted on in the note; read-only to seats | Updates reach each teammate's Claude through the repo, in order, and none is missed or acted on twice |
| F25 | The photo downloader is the lead's (`tools/fetch_images.py`); the Retrieval seat's first mission runs it, checks the result and tunes its settings (changed December 7, 5:20 PM) | The downloader was finished and steady before the seat started; one tool also means everyone's photos and checksums match |
| F26 | The acceptance tests script the Prices & Partners model replies in fixed shapes. Comparables judge: one call whose reply content is `{"judgments": [{"listing_id", "label", "reason"}, ...]}`. Partner subagent: offers a `search_catalog` function tool (argument `query`; more may be added), gets each result back as a `tool` message answering that call, and ends at a reply without tool calls whose content is `{"query_understood", "text", "partner_ids"}`, or at a limit (still a report). `run_partner_search` takes a keyword-only `judge: Callable[[Listing, list[Listing], str \| None], list[JudgedListing]] \| None = None`, a callable with the comparables judge's signature (`target`, `candidates`, `context`; no model client); `None` means the subagent uses `judge_comparables` with the same model client (`llm`) and `model`. The acceptance tests pass a fake judge, so their scripted replies cover only the search loop, and they don't fix how many times it is called (zero included). `price_stats` makes no model calls but the judge's. The seat may propose changes in a "Note for the lead" | Scripted tests need a fixed protocol to replay, so they can check the seat's code without a real model |
| F27 | The 2023 extended range is selected: 75,000 products from 23 departments (`manifests/extended-2023.csv`, summary in `manifests/extended-2023-summary.json`); the raw records are in the private release `data-2023-v1` (`make raw-2023`) | Carries out F3 and F19 once, so the Catalogs and Retrieval seats work from one fixed list |
| F28 | Both catalogs' colors are the v1 zero-shot, thinking-off pass: `manifests/colors-project-2020.jsonl` (9,962 rows) and `manifests/colors-extended-2023.jsonl` (74,991 rows; a product with no usable photo has no row). A thinking-on re-run is optional, if time allows, and would replace both tables with new stamps | Thinking on measured about 10 to 15 points higher on the primary color (Section 4.5), but at about 3.1 s per product the two catalogs would take about 73 hours on Roar, which the schedule doesn't allow (lead, December 7, 9:30 PM) |
| F29 | (December 8) Catalog cleaning, settled with the Catalogs seat (PR #2; rules and counts in `reports/catalogs/2020-quirks.md`): the price and age rules as implemented there; a 2020 sale + list price takes the first (sale) amount; a range ending at the placeholder `$9,999.99` keeps only its low end (`high = low`, `raw` keeps the range); the 2020 `description` is Technical Details without its page boilerplate; the 2023 `source_url` stays empty, and a helper builds a product link on demand, never stored; a 2023 product with no categories gets the top-level name the categorized records of its department use, never a name no other record uses or one containing "Amazon" | The 2020 file has no description column; a placeholder kept as a real high would match every "over $X" filter; a record keeps only what its source has, and one of three built links opened by hand was dead; one name per department keeps category filters and counts whole, and the store is never presented as Amazon (F1) |
| F30 | (December 8) The store is named **Flow**, with the tagline "A store where you don't lift a finger"; NACK stays its assistant. The code and repo names (`nackshop`, `ask-nack-shop`) stay | A fresh brand for the new UI that keeps the thread from Ask NACK; renaming the code mid-build would break every seat's imports for no shopper benefit |
| F31 | (December 8) **Simulated cart and checkout.** The Checkout button makes the main agent fill a cart from the conversation with cart tools (`cart_add`, `cart_remove`, `cart_view`); a line needs one price, taken from a record or a signed partner report, never from the model; the cart rides in the signed conversation state; a `cart` event updates the UI. Cited products reach the UI as a `card` on each `citation` event. Button presses are history messages (`ChatMessage.kind`: `partners`, `checkout`). After a partner run, the main agent writes a short follow-up in the same request. Place order is simulated in the browser: no name, address or payment, nothing sent to any merchant (7.4's "no checkout" holds). Design: `docs/superpowers/specs/2026-12-08-flow-ui-design.md` | Nguyen's "a store where you don't lift a finger": the shopper chats, clicks Checkout and Place order; prices and totals stay facts from records (Principle 3) |
| F32 | (December 8) **OpenRouter providers** for `qwen/qwen4-35b-a3b`: PrimeIntellect (flex tier), then Venice, then AkashML, as both `order` and `only`, with fallbacks on, `quantizations` fp8/bf16, `require_parameters` on and ZDR forced on every call; never `service_tier` or `seed`. Measured on 8 ZDR, non-fp4 endpoints (`reports/agent/openrouter-providers.md`, about $0.05) | Quality first (no fp4), then cost and speed: flex was the cheapest and fastest in the sample; `require_parameters` keeps forced-JSON calls off endpoints without `response_format`. Re-measure under load before the demo |
| F33 | (December 8) **Spend caps and limits:** Ask NACK's caps kept ($5 a day, $10 a week, $15 a month in Chicago time, summed from the ledger; per IP 20 a minute, 100 per 10 minutes, 200 an hour) plus 600 a day per IP; messages up to 2,000 characters, 20 messages and 40,000 characters of history; photos up to 5 MB and 16 million pixels, normalized to a JPEG of at most 1,024 px; 20 agent steps and 180 s per turn, 15 s per tool call; 5 partner runs per conversation; one Cloud Run instance at deploy so the per-IP limiter is exact. Proposal: lead's notes; values in `nackshop.config` | Ask NACK's caps held up in its live run; the additions bound what a stateless API receives and what a partner-heavy session can spend |
| F34 | (December 8) **The look: Washi** (Look A of three paper mockups, picked by Nguyen), revised to a bright page, a landing confirmation sheet with a pressed seal, and an animated return to chatting. Dark mode is optional, built last. Spec: `docs/superpowers/specs/2026-12-08-flow-look-washi.md`. The revised look and the design doc went ahead under Nguyen's standing instruction to keep going while he was away (3:31 PM), for his review | Paper on every surface with ink and one accent; the answer stays the focal point |
| F35 | (December 8, amends F32) `require_parameters` is sent only on calls that carry `response_format` (forced JSON); the agent's tool-calling requests go without it. Found by the first paid smoke run: with it on, those requests matched no endpoint (OpenRouter 404 "No endpoints found") | The flag exists to keep forced-JSON calls off endpoints without `response_format`; on tool calls it only blocked routing. After the change the smoke question was answered via PrimeIntellect for $0.0003 |
| F36 | (December 8, amends F33) The signed conversation state may be up to 1 MiB (`max_state_bytes` 1,048,576; the request limit stays 8 MB). Measured worst case: 5 partner runs of 50 records plus a 20-line cart is about 415 KB, over the old 256 KB | Keeps F33's 5 partner runs per conversation reachable; the size checks still refuse anything bigger, and a typical state is a few KB |
| F37 | (December 9; amends the published Partners handoff `handoffs/2026-12-08-kevin-pr3.md`, "never converted") **Currency conversion for partner price comparisons,** chosen by Nguyen over USD-only. Partner offers in other currencies are converted into dollars at Frankfurter reference rates (v2's default feed, which blends central-bank and other official rates; keyless; no shopper data sent), for comparison only. The merchant's own price comes first everywhere: a converted figure is never stated on its own, only after the merchant's quote and as an approximation ("EUR 30.00 (≈USD 33.33 at the Frankfurter reference rate of 2026-12-08)"). A code-written statistic line over any converted offer opens with "Approximate USD comparison" and how many of its offers were converted, with the rate dates; converted offers may count toward the three-comparable minimum because the line says so; excluded offers keep their explicit count. Code writes every converted figure with the mark `≈USD`; the agent's number checks keep marked figures out of the exact evidence and accept one only when an approximation word or sign directly precedes it, with nothing between but a currency sign or code ("about $33.33", "≈ USD 33.33", "~$33"; also "approximately", "approx.", "roughly", "around"), matched at its written precision; otherwise the usual repair round, then masking. Every `calculate` input is checked against the turn's evidence (exact numbers, the converted figures, the shopper's own words, the same step's results): over a converted figure the result is approximate, over a number found nowhere it adds no evidence; the prompt also says never to convert a currency itself. The report text carries no rate values or timestamps. Rates are cached per UTC day in-process; one refresh runs at a time, outside the lock, with a hard 3 s wait over the whole request (connect, headers and body) and a 512 KB cap; on any failure the comparison falls back to native USD offers with the exclusion count. Partner records and the UI keep native currencies; the cart still prices a partner product at its lowest new USD offer | Shoppers see today's foreign offers compared, while a number no merchant quoted always reads as an approximation (Principle 3). The rates are credited to Frankfurter, not the ECB, because v2 blends many official sources; an ECB-only feed would drop 8 of the 14 non-USD currencies seen in Shopify exploration (`reports/partners/currency-conversion-feasibility.md`) |
| F38 | (December 9; the lead's call on the PR #6 review's D2) **What counts as the same product for a price comparison.** Store listings are presumed new: they never state a condition, and a title saying used, refurbished, renewed or open-box still decides. Colour and size variants of one model (another colour, or a fit size such as S, M, L, a shoe or a helmet size) are the same product. A different capacity or amount (storage, volume, weight, screen size), pack count, bundle, generation or kit is not. Partner offers keep their stated condition, and a missing partner condition is still never presumed new. In the judge's prompt, and in the condition hint `price_stats` gives each store listing | Without it the judge refused nearly every real store comparison: a product's other catalog listings are mostly its colour and size listings, and no store listing states a condition. `COMPARABLE_GROUP` (one helmet in five colours and sizes) is the reference case |
| F39 | (December 9) **`price_stats` fits one tool call (F33's 15 s).** The agent scopes the tool's model client to the tool timeout (a metered client's `deadline`: each call through it waits at most what is left); `price_stats` judges at most 20 candidates, the target included, from 30 search hits; it gives the one judge call what is left less 1 s as its timeout, abandons a hung call at that timeout, and skips the call when under 3 s would be left. The judge call turns reasoning off (OpenRouter `reasoning.effort: "none"`) and bounds `max_tokens` by its candidate count. A judge call that fails, times out or can't start refuses with "Couldn't compare prices right now", never "not enough comparables". Partner runs' clients carry the run's timeout the same way, and the partner judge gets what is left of the run | The PR #6 review estimated 13 to 25 s for 50 candidates with reasoning on, past the tool timeout. OpenRouter can't cancel a non-streamed call, so what bounds an abandoned call is the client's wait plus `max_tokens`. The lead's paid smoke re-measures the latency and checks that the endpoints accept `reasoning` alongside `require_parameters` (F35) |
| F40 | (December 9) **The scripted demo works in production builds.** `?api=scripted` loads the scripted turns as a separate lazy chunk (about 13 kB, fetched only when the parameter is present) and shows a quiet "Scripted demo" stamp while it is on; a plain load never fetches it and talks to the API. Reverses the web plan's rule that fixtures stay out of the production build (Nguyen) | A free, offline demo from the built or deployed app, a backup if the API or a model provider stumbles during a presentation; the main bundle carries no fixtures |
| F41 | (December 9; the lead's rulings on the Catalogs seat's open items) **The store is never presented as Amazon, in category paths too (F1).** The agent and the shopper see whole category paths (search hits join them with " > "; `get_product` and the default document carry them), so every level is cleaned by exact name, in both catalogs, in the step that cleans category paths (`cleaning.clean_category_path`). Renamed: `Amazon Devices & Accessories` to `Devices & Accessories` (the 8 devices; one is the top level, so category filters show the new name), `Amazon Device Accessories` to `Device Accessories`, `Amazon Devices` to `Devices`, `Amazon Fashion Deals` to `Fashion Deals`. Dropped, with the levels below moving up (Amazon programs and promotions this store does not run): `SNAP EBT on Amazon`, `Amazon Student Exclusive - 20% Off Groceries`, `Top Selection from AmazonPets`; a path left empty counts as a record with no category (none is). Kept: `AmazonBasics Accessories`, a brand line, and brand names in general (so a brand that says Amazon is not renamed). 22 extended-2023 records and 2 project-2020 records change; no other level in either catalog says "Amazon". **The specs `ASIN:` line in document text stays rewritten to the record's own id**, never dropped. Also, mechanical cleaning before the 2023 build: invisible separator U+2063 removed; `&not` that isn't written as an entity (`&not;`, `&notin;`) is the word, not the ¬ sign; only real HTML tag names are stripped (a seller's `<PRICE for 1PC ONLY>` note stays); `store` loses Amazon's grocery byline (a lowercase `by` and a run of spaces in the raw value: 3 records), brands that start with By stay as written, and `Unknown` is no brand | Shoppers and the model must never see the store presented as Amazon; an exact-name table is mechanical, and a name the table doesn't list stays as written. A rewritten ASIN line keeps an exact-ASIN keyword search working while no document names another product. Category and brand fields are stored on records and vectors, so the rulings land before the index builds; the 2020 index was not built yet, so changing its paths cost nothing |
| F42 | (December 9; settles the Section 14 item "Partner subagent limits and report format") **Partner subagent limits and report format, as built.** **Limits per run:** the `PartnerLimits()` defaults: 6 model steps (exploration requests and each comparison's judge call), 8 Shopify calls (attempted searches and detail reads, failed and timed-out ones included), 50 listings per model call (stored product groups, offer rows in each snapshot, judge candidates) and 60 s per run (the agent waits at most that plus the 15 s tool timeout), with F33's 5 runs per conversation. Local bounds in `partners/subagent.py`: 96,000 bytes of records and 16,000 characters of report text (lowered from 128,000 and 24,000), 8,192 characters of tool arguments, 16,000 characters of final JSON; an oversized comparison section is dropped whole, with a note. **Report format:** two layers, signed by the server: the normalized `PartnerProduct` records the shopper saw (native currencies, Shopify-inferred fields flagged), and text assembled by code: "I understood your request as: …", the model's qualitative sentence (no digits, prices, money words, URLs or judge labels, else a fixed sentence), the run's notes (limits, failures, omissions), counts and the Inferred and external notices, then code-written comparison sections (F37 marks). The model ends with `{"query_understood", "text", "partner_ids"}`; its prompt is a written procedure plus two report-format examples with invented IDs (their few-shot vs zero-shot comparison, 7.6, is not measured yet) | Five worst-case reports at the old bounds plus a full 20-line cart signed to 1,040,571 bytes, 99% of F36's 1 MiB `max_state_bytes`, so a fifth run could be refused as `partner_limit`; at the new bounds 767,524 bytes (73%) with mostly-ASCII text, and still under 1 MiB with 3-byte (CJK) text (the text bound counts characters, the state limit bytes), checked by `tests/unit/partners/test_report_bounds.py`. This supersedes F36's measured worst case of about 415 KB, which used typical-size records. A typical report is far below either bound. Every number in the text stays code-written (Principle 3) |
| F43 | (December 9; amends F38 with the lead's two rulings) **The comparables judge: a zero-shot written procedure, a target rule, and two amendments to F38.** (1) **Target rule** (`JUDGE_TARGET_RULE`): when the target is among the candidates (`price_stats` and the partner comparison always send it), it is labelled like any candidate, by the same rules: a store target is `same_new` unless its title says used, refurbished, renewed or open-box (then `same_used`); a partner target follows its condition, stated or Shopify-inferred. (2) **Gendered versions** (the lead's ruling, amending F38): men's and women's versions of one model (likewise boys' and girls') are different products, not size variants; each has its own fit and price, and counting them together gives a misleading "lowest" (reference case: the Macroblade 84 ABT, $67.99 women's, $259.99 men's). (3) **Inferred condition** (the lead's ruling, amending F38; it replaced an earlier ruling of the same night that counted an inferred condition as missing): a Shopify-inferred condition is condition evidence. An offer whose condition is new, inferred or not, can be `same_new`, and used or secondhand can be `same_used`; wherever a shopper sees it, the inference is disclosed (as the partner report already does), and it is never described as verified. An offer with no condition at all is still `unclear` and never presumed new. Production marks every known Shopify condition as inferred (`normalize.py`; `pricing.py` appends "(Shopify-inferred condition)"), so counting it as missing would have stopped every partner new-price comparison. All three are in the judge's prompt; (2) and (3), with F38's variant rule, also in the partner subagent's exploration prompt. (4) **No worked examples** (7.6) | Round 1 (`reports/partners/judge-label-eval.md`): the prompt shipped before labelled the target itself `unclear` in 49 of 94 valid calls, so every comparison lost a listing; a first target sentence, written from that run and checked only in-sample, made a renewed store target `same_new`, against F38. Round 2 corrected it and ran under a first ruling (3) that counted an inferred condition as missing; its partner cases mostly carried bare "new" hints production never sends. Round 3, on 31 cases (225 candidates; not held out: 12 cases were written after round 1, and references were set by the rulings), with every partner hint as production builds it, compared the shipped zero-shot prompt with the same prompt plus worked examples, 5 repeats each on the production routing: 1,091 of 1,105 scored labels acceptable against 1,073 of 1,098; no false `same_new` or `same_used` among scored labels in either; 1 listing lost from a statistic against 21; all 125 same-product partner offers with an inferred "new" `same_new`, all 55 with an inferred "used" `same_used`, all 35 with no condition `unclear`; every renewed target `same_used`, every gendered version `different_model`, and the unisex and kids'-size controls `same_new`; median 1.6 s, at most 5.7 s for 20 listings. The examples did not beat the zero-shot version, so 7.6 keeps it zero-shot, as for the color pass. Model-checked; an independent check is pending. About $0.034, $0.031 and $0.033 for the three rounds |
| F44 | (December 9) **The real retriever, wired** (the lead's integration of the Retrieval seat's PR #5). `RETRIEVER` picks the store search: `fixture` forces the fixture catalogs (local work before an index exists); `auto`, the default, uses `AtlasRetriever` once its code is real and `VOYAGE_API_KEY` and `MONGO_URI_PROJECT` are set, else the fixture catalogs with a warning, except on Cloud Run (`K_SERVICE` set), where `auto` means `atlas`; `atlas` refuses to start without them, and any other value fails at settings load. Once Atlas is chosen it never falls back: a startup check reads each catalog (products and vectors there, both search indexes queryable). A project catalog that can't serve stops the API, with a message naming `RETRIEVER=fixture`; an extended range that can't serve (not built, `MONGO_URI_EXTENDED` unset or malformed, or built at another dimension) stays out with a warning, and its searches and facet counts return a tool error saying so, never an empty result; a restart picks up a later build. The query embedder takes the dimension the project's vector index was built at (`numDimensions`, checked against a stored vector), so there is no dimension setting to disagree with the index. Query embeddings: one attempt of at most `voyage_query_timeout_s` (5 s) and at most one retry (`voyage_query_retries`), both inside the tool's 15 s (F33), then a tool error (a Voyage server error gives it at once); each answered call is a $0 ledger entry (`free`, Section 9) on the turn's meter. `/api/health` names the retriever and the catalogs it can search. The deploy sets `RETRIEVER=atlas` explicitly, and its post-deploy check asserts that `/api/health` reports `retriever: atlas` with `project-2020`. Search floors: only `sorted_within` 0.05 is on (a price or rating sort keeps the products close to the best match); the measured relevance floors (`VOYAGE_512_FLOORS`, 0.72) stay off until re-measured on the built index with the current document fields and short brand or model queries, because switched on unmeasured they could empty a real search | A missing index or a missing secret must never read as "we don't carry that"; the project catalog is the assignment and the extended range is the optional second tier; the index itself is the one record of its dimension; the PR #5 review found a rate-limited query could retry for minutes |
| F45 | (December 9) **The end-to-end answer judge** (Section 10, the lead's eval, `reports/agent/e2e_eval.py`). One call per answer to `anthropic/claude-haiku-5.5` through OpenRouter's zero-data-retention endpoints only (`zdr`, `data_collection: deny`, `require_parameters`), reasoning effort max, strict JSON with each reason before its verdict (relevance pass/partial/fail, groundedness pass/fail with the unsupported claims, correctness against the gold record), given the question, the answer, the turn's tool outputs and the gold record; a judge failure is recorded apart from the answer. Gold comes from the catalog records by code, never from a model; verdicts are reported as model-judged. Code metrics beside it: gold product cited, price exactness (a masked figure counts as failed), cost, latency. Runs use an in-memory ledger (`build_services(ledger=...)`) | A different model family from the agent (it would grade itself), strong enough to check claims against long tool outputs, Ask NACK's judge; at max effort a full 43-question run costs about $0.3-0.5 |
| F46 | (December 9; the Catalogs seat's C1, settled by the lead on the field study) **The document fields: all nine (`v09_all`: title, category, about, description, specs, price, age, brand, color).** By the plan's rule (`reports/catalogs/field-study-plan.md`) on 600 text queries and 2,000 photo queries over 2020 at 512 dimensions: Recall@10 0.942 against 0.890 for the old default (title, category, about), every gain's paired interval above zero (`reports/catalogs/field-study.md`). Provisional: the queries were written from main photos by a model, not Adi's held-out set, so the color gain is likely inflated; a six-field variant found after the results (v10, no specs, price or age) ties it and is re-scored on Adi's held-out queries before any switch (free from the cached vectors). The 2023 range's fields are decided separately (about 38M tokens at v09_all) | The brief's first task is the optimal combination of attributes; v09_all is the rule's pick among the planned variants and costs nothing more for 2020 |
| F47 | (December 9; the Retrieval seat's Recall@k, `reports/retrieval/recall.md`) **Both catalogs are indexed at 512 dimensions.** On the 2020 catalog 512 and 1,024 are indistinguishable for photo and text queries (paired intervals include zero), Voyage beats CLIP by about 26 points of Recall@1, and the 2023 range fits the 350 MB budget only at 512 (about 306 MB with the compact layout, 382 MB at 1,024; `reports/retrieval/size-2023.md`). The API reads the dimension from the built index (F44) | Same quality, half the vector storage, and the only size that fits cluster B |

## 14. Open items

| Item | Owner |
|---|---|
| Color pass with thinking on: optional, if time allows (F28; Section 4.5) | Nguyen |
| Documentation and research report plan | Nguyen, later |

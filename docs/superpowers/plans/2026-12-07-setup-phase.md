# Setup Phase Implementation Plan

> **Status:** executed on 2026-12-07; kept as a record, not instructions. The code and `ARCHITECTURE.md` are the source of truth; where they differ from this plan, they win.

**Goal:** Land the shared scaffolding every seat builds on (package, tooling, contracts, fixtures, fakes, stubs, acceptance tests, local Atlas, product lists, color table) so each seat works independently from tonight.

**Architecture:** One Python package `nackshop` under `src/`, one folder per area (ARCHITECTURE.md 12.1). Contracts are pydantic models and protocols in `nackshop.contracts`; each seat's entry points exist tonight as `@stub`-marked functions in the seat's own folder, with acceptance tests that skip (reason `STUB:`) until the seat removes the marker. Long data jobs (photo download, 2023 selection stream, color pass) run as background processes; their scripts are built and reviewed like any task.

**Tech Stack:** Python 3.12, uv (`uv_build`), pydantic 2, pydantic-settings, pymongo, pandas + pyarrow, Pillow, httpx, openai (OpenAI-compatible client for OpenRouter and Roar), voyageai, FastAPI, pytest, ruff, Docker Compose with `mongodb/mongodb-atlas-local`.

**Spec:** `ARCHITECTURE.md` (every decision; Sections 4, 5, 6, 7, 12). Seat guides: `docs/seats/*.md`. Conventions copied from the team's earlier project (read-only): `pyproject.toml`, `Makefile`, `tests/conftest.py`, `src/nack/contracts/stub.py`, `src/nack/testing/`.

## Global Constraints

- Python `>=3.12,<3.13`; package `nackshop` at `src/nackshop/`; build backend `uv_build`; all Python runs through `uv run`.
- ruff: line length 100, target py312, lint rules `E,F,I,UP,B`; `make lint` = `ruff check .` + `ruff format --check .`.
- Tests never make network or paid calls and never see real keys (autouse guards in `tests/conftest.py`). The only exception: tests marked `atlas` may connect to `localhost`/`127.0.0.1` (local Atlas container) and skip with reason `NEEDS ATLAS-LOCAL: run make up` when it is not running.
- Stub marker: `STUB_ATTR = "__nackshop_stub__"`, `STUB_SKIP_PREFIX = "STUB:"`. Acceptance tests call `skip_if_stub(...)` first.
- Folder ownership exactly as ARCHITECTURE.md 12.1. Seat stubs live in the seat's folder; contracts, testing helpers, acceptance tests, `Makefile`, `pyproject.toml`, `uv.lock` are the lead's.
- Catalog names: `"project-2020"`, `"extended-2023"`. Listing years: 2020 and 2023. Currency `"USD"`.
- Databases: `adsp32027_project`, `adsp32027_extended` (catalogs), `adsp32027_live` (conversations, traces, ledger). Env names: `MONGO_URI_PROJECT`, `MONGO_URI_EXTENDED`, `VOYAGE_API_KEY`, `OPENROUTER_API_KEY`, `LI_API_KEY`, `LI_BASE_URL`.
- Color list, exactly: black, white, gray, silver, red, pink, orange, yellow, gold, green, blue, purple, brown, beige, clear, multicolor.
- Comparables labels (contract values): `same_new`, `same_used`, `same_bundle`, `comparable`, `different_model`, `accessory`, `not_comparable`, `unclear`.
- Image cache: `data/images/project/<id>.jpg`, `data/images/extended/<id>.jpg`. Nothing under `data/` is committed; no Amazon photos are committed anywhere (fixture images are synthetic).
- Subagents never commit or push. The lead reviews, commits per task, and pushes once at the end of Wave 3 (tonight only: pushing `pyproject.toml` early would tell teammates' Claude the code has landed before it has).
- Never print, log or commit keys. Never read `.env` or `*credentials*` files.

## Review Focus

1. **Sparse records.** A 2020 product with no price, no category, no age and no photo must still validate as a `ProductRecord` (Task 2 tests it).
2. **Bad price shapes.** `low > high`, zero or negative prices, or a listing year that doesn't match the catalog must fail validation (Task 2).
3. **The network guard vs local Atlas.** `atlas` tests reach `localhost` only; an `atlas` test that tries any other host still fails (Task 1).
4. **Stub skips are counted, not passed.** `make progress` reports stub skips per seat as unfinished, and a module containing stubs imports cleanly (Tasks 1, 5).
5. **Photo search on the shopper's own image.** Searching with a fixture product's own image returns that product first (FakeEmbedder is deterministic on bytes), so photo plumbing is tested for real (Task 5).

---

## Wave 1 (in order)

### Task 1: Package skeleton, tooling, config, test guards, CI

**Files:**
- Create: `pyproject.toml`, `uv.lock` (via `uv lock`), `.python-version` (`3.12`), `Makefile`, `src/nackshop/__init__.py`, `src/nackshop/config.py`, one `__init__.py` in each of `contracts/ testing/ catalogs/ retrieval/ partners/ pricing/ enrichment/ agent/ api/ ledger/` under `src/nackshop/`, `tests/conftest.py`, `tests/unit/test_config.py`, `tests/unit/test_guards.py`, `.github/workflows/ci.yml`, `tools/fetch_raw.py`.
- Keep: `.github/workflows/folders.yml`, `tools/*` (existing scripts must pass `make lint`; fix lint only, no behavior change).

**Interfaces:**
- Produces: `nackshop.config.Settings` (pydantic-settings, `env_file=".env"`, `extra="ignore"`) with `mongo_uri_project`, `mongo_uri_extended`, `voyage_api_key`, `openrouter_api_key`, `li_api_key` (all `SecretStr | None = None`), `li_base_url: str = "http://192.168.1.89:8080"`, `data_dir: Path = Path("data")`, `local_mongo_uri: str = "mongodb://localhost:27019/?directConnection=true"`; `get_settings() -> Settings` (`lru_cache`); constants `DB_PROJECT`, `DB_EXTENDED`, `DB_LIVE`.
- Produces: pytest marker `atlas` (registered in `pyproject.toml`); autouse fixtures `_no_keys` and `_no_network` in `tests/conftest.py`.
- Produces: Makefile targets `help venv lint fmt test progress up down test-atlas raw-2020 raw-2023` (`progress`, `up`, `down`, `test-atlas` may print "added in Task 5/6" until those tasks land).

- [ ] **Step 1: Dependencies.** `[project].dependencies`: pydantic, pydantic-settings, pyyaml, httpx, numpy, pandas, pyarrow, pillow, pymongo, openai, voyageai, fastapi, uvicorn[standard], rich, typer, mcp. Dependency groups: `dev` = pytest, ruff; `clip` = open-clip-torch, torch (CLIP baseline; not installed in CI). Use current floors from PyPI. Pre-adding every seat's expected dependency is deliberate: seats cannot change `pyproject.toml` or `uv.lock`.
- [ ] **Step 2: Write the failing guard tests** in `tests/unit/test_guards.py`:

```python
def test_internet_is_blocked():
    with pytest.raises(RuntimeError, match="network access is disabled"):
        socket.create_connection(("example.com", 443), timeout=1)

def test_keys_are_hidden(monkeypatch):
    assert get_settings().openrouter_api_key is None

@pytest.mark.atlas
def test_atlas_marker_still_blocks_other_hosts():
    with pytest.raises(RuntimeError, match="network access is disabled"):
        socket.create_connection(("example.com", 443), timeout=1)
```

  and `tests/unit/test_config.py`: defaults (`li_base_url`, `data_dir`, `local_mongo_uri`), env override of `LI_BASE_URL`, `DB_*` constants.
- [ ] **Step 3: Implement** `config.py` and `tests/conftest.py` following the midterm's `tests/conftest.py` (blocked `socket.connect`/`create_connection`, `.env` disabled, key variables removed), plus: for tests marked `atlas`, allow connections whose host is `localhost`, `127.0.0.1` or `::1`, and skip the test with `NEEDS ATLAS-LOCAL: run make up` when `local_mongo_uri` does not answer a ping within 2 s.
- [ ] **Step 4: `tools/fetch_raw.py`** (stdlib): `raw-2020` downloads the pinned Parquet URL to `data/raw/2020/0000.parquet` and verifies sha256 `e35c8d88821860cbd3ddd8108f5f626265f68f475c56134df28f1767c62e4567` (skip if present and valid; delete and fail on mismatch). `raw-2023` runs `gh release download data-2023-v1 --pattern extended-2023-raw.jsonl.gz --dir data/raw/2023` and verifies the sha256 recorded in `manifests/extended-2023-summary.json`.
- [ ] **Step 5: CI** `.github/workflows/ci.yml` (on pull_request and push to main): checkout, `astral-sh/setup-uv` with cache, `uv sync --locked`, `make lint test`. Use the action versions the midterm's `ci.yml` uses.
- [ ] **Step 6: Verify.** `uv sync && make lint && make test` → all pass (the `atlas` test skips with `NEEDS ATLAS-LOCAL`). `make help` lists every target.
- [ ] **Step 7: Lead commits** `Setup: package, tooling, config, test guards, CI`.

### Task 2: Data contracts (records, colors, IDs, stub marker)

**Files:**
- Create: `src/nackshop/contracts/stub.py`, `products.py`, `colors.py`, `ids.py`; `tests/unit/contracts/test_products.py`, `test_colors.py`, `test_ids.py`, `test_stub.py`.

**Interfaces:**
- Produces (`contracts/stub.py`): `stub(obj)`, `is_stub(obj) -> bool`, `STUB_ATTR`, `STUB_SKIP_PREFIX` (copy the midterm's `stub.py`, renamed).
- Produces (`contracts/products.py`): `Catalog = Literal["project-2020", "extended-2023"]`; `LISTED_YEAR: dict[Catalog, int]`; `Price(low: float, high: float, raw: str, listed_year: int, currency: Literal["USD"] = "USD")`; `Age(min_months: int | None, max_months: int | None, raw: str)`; `ProductRecord(id, catalog, title, category_path: list[str] = [], price: Price | None = None, age: Age | None = None, brand: str | None = None, rating: float | None = None, rating_count: int | None = None, about: str | None = None, specs: str | None = None, description: str | None = None, main_image_url: str | None = None, source_url: str | None = None, extras: dict[str, Any] = {})`, `extra="forbid"`.
- Produces (`contracts/colors.py`): `COLORS: tuple[str, ...]` (the 16, in the Global Constraints order), `Color = Literal[...]`, `ColorRecord(product_id: str, color_primary: Color | None, color_secondary: Color | None, model: str, prompt_version: str, created_at: datetime)`, `COLOR_PROVENANCE = "judged by a model from the photo"`.
- Produces (`contracts/ids.py`): `product_id_from_url(url: str) -> str | None`; `PLACEHOLDER_IMAGE_URLS: frozenset[str]`; `main_image_url(urls: Iterable[str]) -> str | None`; `split_image_field(value: str | float | None) -> list[str]` (the 2020 `Image` column: `|`-separated, NaN → `[]`); `image_path(catalog: Catalog, product_id: str, data_dir: Path) -> Path`.

- [ ] **Step 1: Failing tests** (key assertions; one test function each):
  - `ProductRecord(id="B07ABCDEF1", catalog="project-2020", title="X")` validates (sparse record).
  - `Price(low=5, high=3, ...)`, `Price(low=0, ...)`, `Price(low=-1, ...)` raise `ValidationError`; `Price(low=9.99, high=9.99, raw="$9.99", listed_year=2020)` is fine.
  - A `project-2020` record with `listed_year=2023` raises; an `extended-2023` record with 2023 is fine.
  - `id` must match `^[A-Z0-9]{10}$`; empty `title` raises; unknown field raises (`extra="forbid"`).
  - `Age(min_months=None, max_months=None, raw="")` raises; `Age(min_months=36, max_months=24, ...)` raises.
  - `ColorRecord` with `color_primary=None` and a secondary raises; secondary equal to primary raises; `"teal"` raises; `len(COLORS) == 16`.
  - `product_id_from_url("https://www.amazon.com/Some-Name/dp/B07ABCDEF1")` → `"B07ABCDEF1"`; a URL without `/dp/` → `None`.
  - `main_image_url([PLACEHOLDER, "https://.../a.jpg", "https://.../b.jpg"])` → the `a.jpg` URL; only placeholders → `None`.
  - `image_path("extended-2023", "B07ABCDEF1", Path("data"))` → `Path("data/images/extended/B07ABCDEF1.jpg")`.
  - `stub` marks a function and a class; `is_stub` on an instance of a stub class is `True`.
- [ ] **Step 2: Run** `uv run pytest tests/unit/contracts -q` → fail.
- [ ] **Step 3: Implement.** Take the placeholder URL(s) from the real raw file (`data/raw/2020/0000.parquet`, column `Image`) and pin them as literals; the manifest script `manifests/build_project_2020.py` uses the same rule, so check they agree.
- [ ] **Step 4: Run** → pass; `make lint` clean.
- [ ] **Step 5: Lead commits** `Contracts: product record, color record, IDs, stub marker`.

### Task 3: Runtime contracts (retrieval, pricing, partners, tools, events, ledger, LLM)

Runs in parallel with Task 2 (separate files). Imports `Catalog`, `Price`, `ProductRecord` and `Color` from Task 2's modules, so its tests run after Task 2 lands.

**Files:**
- Create: `src/nackshop/contracts/retrieval.py`, `pricing.py`, `partners.py`, `tools.py`, `events.py`, `ledger.py`, `llm.py`; `tests/unit/contracts/test_runtime_contracts.py`.

**Interfaces (produces):**
- `retrieval.py`: `Sort = Literal["relevance", "price_asc", "price_desc", "rating"]`; `SearchFilters(catalogs: list[Catalog] = ["project-2020"], category_prefix: list[str] | None = None, price_min: float | None = None, price_max: float | None = None, colors: list[Color] = [], age_months: int | None = None, min_rating: float | None = None)`; `SearchRequest(text: str | None = None, image: bytes | None = None, filters: SearchFilters = SearchFilters(), sort: Sort = "relevance", k: int = 8)` (text or image required; `1 <= k <= 50`); `Hit(product_id, catalog, score, title, price: Price | None, category_path, color_primary, color_secondary, main_image_url, rating, rating_count)`; `FacetField = Literal["category", "color", "brand", "price_band"]`; `FacetRequest(field, filters, text: str | None = None)`; `FacetCount(value: str, count: int)`; `IndexStats(catalog, products: int, vectors: int, dim: int, missing_images: int)`; protocols `Embedder` (`model: str`, `dim: int`, `embed_documents(list[str]) -> list[list[float]]`, `embed_images(list[bytes]) -> list[list[float]]`, `embed_query(str) -> list[float]`) and `Retriever` (`search(SearchRequest) -> list[Hit]`, `facets(FacetRequest) -> list[FacetCount]`, `get_products(list[str]) -> list[ProductRecord]`).
- `pricing.py`: `ComparableLabel` (the 8 values); `Listing(listing_id: str, title: str, price: float, source: Literal["project-2020", "extended-2023", "partner"], condition_hint: str | None = None, url: str | None = None)`; `JudgedListing(listing_id, label: ComparableLabel, reason: str)`; `PriceStatsRequest(product_id: str, context: str | None = None)`; `PriceStats(basis: Literal["new", "used"] | None, count: int, lowest: float | None, median: float | None, highest: float | None, kept_ids: list[str], refused: str | None)` (when `refused` is set, the three numbers are `None`); `MAX_JUDGE_CANDIDATES = 50`, `MIN_COMPARABLES = 3`.
- `partners.py`: `PartnerOffer(merchant: str, price: float, currency: str = "USD", condition: Literal["new", "used", "refurbished", "unknown"] = "unknown", url: str, inferred_fields: list[str] = [])`; `PartnerProduct(partner_id: str, title: str, image_url: str | None, offers: list[PartnerOffer], attributes: dict[str, str] = {}, source: Literal["shopify", "external"])`; `PartnerLimits(max_steps: int = 6, max_catalog_calls: int = 8, max_listings_per_call: int = 50, timeout_s: float = 60)`; `PartnerReport(query_understood: str, records: list[PartnerProduct], text: str, created_at: datetime, catalog_calls: int)`; `SignedPartnerReport(report: PartnerReport, signature: str)`; protocol `PartnerCatalog` (`search(query: str, *, image: bytes | None = None, price_max: float | None = None, limit: int = 20) -> list[PartnerProduct]`, `get(partner_id: str) -> PartnerProduct | None`).
- `tools.py` (the model's tool inputs): `SearchToolInput(text: str | None = None, use_shopper_photo: bool = False, filters: SearchFilters, sort: Sort = "relevance", k: int = 8)`; `FacetsToolInput(field: FacetField, filters: SearchFilters, text: str | None = None)`; `GetProductsInput(ids: list[str])` (1–10); `CalculateInput(op: Literal["sum", "difference", "product", "ratio", "percent_of", "percent_change", "discount", "min", "max", "mean", "median"], values: list[float])`; `CalculateOutput(op, values, result: float)`; `ConvertUnitsInput(value: float, from_unit: str, to_unit: str)`; `ConvertUnitsOutput(value, from_unit, to_unit, result: float)`; `AskPartnersInput(request: str)`; `SuggestPartners(reason: str)`; `tool_schema(model: type[BaseModel]) -> dict` (JSON schema for the OpenAI tools format).
- `events.py`: SSE events, a discriminated union on `type`: `StepEvent("step", label)`, `ToolCallEvent("tool_call", call_id, name, arguments: dict)`, `ToolResultEvent("tool_result", call_id, name, summary, product_ids: list[str])`, `TextEvent("text", delta)`, `CitationEvent("citation", product_id, catalog: Catalog | Literal["partner"])`, `SuggestPartnersEvent("suggest_partners", reason)`, `PartnerReportEvent("partner_report", report: SignedPartnerReport)`, `DoneEvent("done", cost_usd: float)`, `ErrorEvent("error", message)`; `Event` (the union); `parse_event(data: dict) -> Event`.
- `ledger.py`: `LedgerEntry(time: datetime, who: str, purpose: str, provider: str, model: str, request_id: str | None, input_tokens: int = 0, output_tokens: int = 0, pixels: int = 0, cost_usd: float, cost_source: Literal["provider", "list_price", "free"])`.
- `llm.py`: protocol `ChatClient`: anything with `.chat.completions.create(**kwargs)` returning an `openai.types.chat.ChatCompletion` (the OpenAI SDK's shape, used for both OpenRouter and Roar).

- [ ] **Step 1: Failing tests:** `SearchRequest()` raises (neither text nor image); `k=0` and `k=51` raise; `SearchFilters()` defaults to the project catalog only; `PriceStats` with `refused="fewer than 3 comparables"` and a non-null `median` raises; `ComparableLabel` has 8 values; `GetProductsInput(ids=[])` and 11 IDs raise; `parse_event` round-trips every event type (`model_dump` then `parse_event`); `tool_schema(CalculateInput)` has `"op"` with an `enum`; a `PartnerReport` with 51 records raises.
- [ ] **Step 2: Run** `uv run pytest tests/unit/contracts/test_runtime_contracts.py -q` → fail.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** → pass; `make lint` clean.
- [ ] **Step 5: Lead commits** `Contracts: retrieval, pricing, partners, tools, events, ledger`.

---

## Wave 2a (parallel, after Wave 1)

### Task 4: Fixtures and fakes

**Files:**
- Create: `fixtures/build_fixtures.py` (lead's builder; run once, output committed), `fixtures/raw/project-2020-sample.parquet` (60 raw rows), `fixtures/raw/extended-2023-sample.jsonl` (20 raw records from the selected 2023 products, or from a small department if the selection hasn't finished), `fixtures/records/project-2020.jsonl` (50 records), `fixtures/records/extended-2023.jsonl` (20 records), `fixtures/colors.jsonl`, `fixtures/manifests/project-2020.csv`, `fixtures/manifests/extended-2023.csv`, `fixtures/images/project/<id>.jpg`, `fixtures/images/extended/<id>.jpg`; `src/nackshop/testing/__init__.py`, `embedder.py`, `llm.py`, `partners.py`, `fixtures.py`, `acceptance.py`, `retriever.py`, `documents.py`; `tests/unit/testing/test_fakes.py`, `test_fixtures.py`.

**Interfaces (produces):**
- `FakeEmbedder(dim: int = 1024)`: `model = "fake"`; `embed_documents`, `embed_images`, `embed_query`; deterministic unit vectors from sha256 of the text or image bytes (same input, same vector); counts calls. Satisfies `Embedder`.
- `ScriptedLLM(replies: list[ScriptedReply])`, `ScriptedReply(content: str | None = None, tool_calls: list[tuple[str, dict]] = [], prompt_tokens: int = 10, completion_tokens: int = 5)`: `.chat.completions.create(**kwargs)` returns a real `openai.types.chat.ChatCompletion` built from the next reply and records `kwargs` in `.requests`; raises `AssertionError("ScriptedLLM ran out of replies")` when exhausted. Satisfies `ChatClient`.
- `FakePartnerCatalog(products: list[PartnerProduct])`: substring match on title for `search`, counts calls in `.calls`; satisfies `PartnerCatalog`. `fixture_partner_products() -> list[PartnerProduct]` (8 synthetic products, two sharing a universal product with new and used offers).
- `testing/fixtures.py`: `ROOT`, `FIXTURES`; `raw_2020_sample() -> pandas.DataFrame`; `raw_2023_sample() -> list[dict]`; `fixture_records(catalog: Catalog) -> list[ProductRecord]`; `fixture_colors() -> list[ColorRecord]`; `fixture_image(catalog: Catalog, product_id: str) -> bytes`; `fixture_manifest(catalog: Catalog) -> pandas.DataFrame`.
- `testing/acceptance.py`: `skip_if_stub(*targets)` (midterm's version, renamed).
- `testing/retriever.py`: `FixtureRetriever(records: list[ProductRecord], colors: list[ColorRecord] = [], images: Mapping[str, bytes] = {})`, an in-memory `Retriever` for seats that need one before the real one exists (Prices & Partners, the agent): keyword search by case-insensitive word overlap on title and category path (score = overlap count, ties by product ID), every `SearchFilters` field applied, every `Sort`, image search by exact bytes match against `images`, `facets`, `get_products` (in the order asked, unknown IDs dropped).
- `testing/documents.py`: `simple_document(record: ProductRecord, color: ColorRecord | None = None) -> str`, a deterministic test renderer (title, category path, colors) so the Retrieval seat's tests never wait on the Catalogs seat's `render_document`.

- [ ] **Step 1: Choose the 60 raw 2020 rows** to cover every quirk in `reports/catalogs/` seed and ARCHITECTURE 4.1: a price range, a missing price, a messy price, an age, no category, boilerplate text, lost spaces in spec keys, the duplicate ASIN (both rows), a product with no real image, 3+ near-identical products of one kind (comparables for pricing tests). The 2023 sample covers: a MAIN-variant image not first, missing rating, price as a string.
- [ ] **Step 2: Fixture records** are built mechanically by `build_fixtures.py` from the samples, then hand-checked: they are test data for retrieval and pricing, not the Catalogs seat's cleaning, and must say so in a header comment. Synthetic images: 64 x 64 JPEG, a solid fill in the product's fixture color plus a deterministic shape keyed by the ID; `fixtures/colors.jsonl` matches those fills (`model="fixture"`).
- [ ] **Step 3: Failing tests:** every fixture record validates; record IDs equal manifest IDs; every record has an image file; `FakeEmbedder` returns identical vectors for identical bytes and unit norm; `ScriptedLLM` returns a tool call that parses as `ChatCompletion` with the given name and JSON arguments, records requests, and raises when exhausted; `FakePartnerCatalog.search("x")` counts calls; `FixtureRetriever` honors `price_max`, `colors` and `catalogs` filters on every hit, sorts `price_asc` ascending, returns a product first for its own image bytes, and `get_products` keeps the asked order; `simple_document` is deterministic and contains the title.
- [ ] **Step 4: Implement, run** `uv run pytest tests/unit/testing -q` → pass; `make lint` clean. Fixtures total under 2 MB.
- [ ] **Step 5: Lead commits** `Fixtures and fakes`.

### Task 6: Local Atlas (Compose) and the Atlas smoke test

**Files:**
- Create: `docker-compose.yml`, `tests/acceptance/platform/test_atlas_local.py`; modify `Makefile` (`up`, `down`, `test-atlas`).

**Interfaces:** Produces the `atlas` service on `localhost:27019` (`mongodb/mongodb-atlas-local`, a pinned tag, named volume, healthcheck); `make up` waits until it answers a ping (fails after 90 s with a hint); `make test-atlas` = `make up` then `uv run pytest -m atlas`.

- [ ] **Step 1: Failing test** (marked `atlas`): insert 20 docs with 8-dim vectors and fields `catalog`, `price_low`, `color_primary`; create a `vectorSearch` index with those as filter fields and a `search` (keyword) index on `title`; wait until both are queryable (poll, 60 s max); a `$vectorSearch` with filter `price_low < 10` returns only matching docs ordered by score; a `$search` on a title word returns that doc first. Drop the database at the end.
- [ ] **Step 2: Implement** Compose and the Makefile targets.
- [ ] **Step 3: Verify** `make test-atlas` → pass; `make down`; `make test` (no container) → the test skips with `NEEDS ATLAS-LOCAL`.
- [ ] **Step 4: Lead commits** `Local Atlas stack and smoke test`.

### Task 7: Docs for the landed code

**Files:**
- Modify: `CLAUDE.md` (replace Section 0 with the landed-code workflow; stay under about 150 lines), `docs/seats/catalogs.md`, `docs/seats/retrieval.md`, `docs/seats/prices-and-partners.md` ("After the code lands": exact stub names, acceptance test paths, `make` commands), `ARCHITECTURE.md` (status line; decision log F18–F20; Section 12.1 adds `fixtures/` and `tests/acceptance/platform/` as the lead's and the color table under `manifests/`; close the color-model open item), `README.md` (quick start).

- [ ] **Step 1: `CLAUDE.md` Section 0** becomes: every session, check the time and sync (`git fetch`, `git merge origin/main` on a seat branch); `uv sync`; `make test` and `make progress` show the seat's stub count; `make up` before `make test-atlas`; data commands (`make raw-2020`, `make raw-2023`, photos from the Retrieval seat's downloader). Keep Sections 1–7 except anything that says the code is coming.
- [ ] **Step 2: Decision log entries** (dated 2026-12-07):
  - F18: Color pass tonight on Roar with `gemma-4-26b`, thinking off, main photo, two workers; the table is committed at `manifests/colors-project-2020.jsonl` (model and prompt version on every row).
  - F19: 2023 selection details: excluded departments Books, CDs_and_Vinyl, Digital_Music, Gift_Cards, Kindle_Store, Magazine_Subscriptions, Movies_and_TV, Software, Subscription_Boxes, Video_Games, Unknown. Main photo = the MAIN-variant image (else the first), `large` size. The 1,000+ weights count eligible products only. Duplicates across departments are kept in the alphabetically first department.
  - F20: Fixtures are the lead's; fixture images are synthetic (no Amazon photos in git); fixture records are mechanical test data, not the Catalogs seat's cleaning.
- [ ] **Step 3: Lead reviews and commits** `Docs: the setup-phase code has landed`.

## Wave 2b (after Tasks 4 and 6)

### Task 5: Seat stubs, acceptance tests, `make progress`

**Files:**
- Create (stubs, owned by the seats from tonight): `src/nackshop/catalogs/project.py`, `extended.py`, `document.py`; `src/nackshop/retrieval/index.py`, `search.py`; `src/nackshop/pricing/stats.py`, `judge.py`, `tool.py`; `src/nackshop/partners/client.py`, `subagent.py`.
- Create (lead's): `tests/acceptance/catalogs/test_records.py`, `test_document.py`; `tests/acceptance/retrieval/test_index_and_search.py` (marked `atlas`); `tests/acceptance/pricing/test_stats.py`, `test_judge.py`; `tests/acceptance/partners/test_subagent.py`; `tools/progress.py`; Makefile `progress`.

**Interfaces (each stub raises `NotImplementedError` and carries `@stub`):**
- `catalogs.project.build_project_records(raw: pandas.DataFrame) -> list[ProductRecord]`
- `catalogs.extended.build_extended_records(raw: Iterable[dict], manifest: pandas.DataFrame) -> list[ProductRecord]`
- `catalogs.document`: `DocField = Literal["title", "category", "about", "specs", "description", "price", "age", "brand", "color"]`; `DEFAULT_FIELDS: tuple[DocField, ...] = ("title", "category", "about")`; `render_document(record: ProductRecord, color: ColorRecord | None = None, fields: Sequence[DocField] = DEFAULT_FIELDS) -> str`. Public entry point: the Retrieval seat imports it.
- `retrieval.index.build_index(records: list[ProductRecord], colors: list[ColorRecord], image_for: Callable[[str], bytes | None], embedder: Embedder, db: pymongo.database.Database, *, catalog: Catalog, render: Callable[[ProductRecord, ColorRecord | None], str]) -> IndexStats` (production passes `nackshop.catalogs.document.render_document`; tests pass `nackshop.testing.documents.simple_document`, so the Retrieval seat never waits on the Catalogs seat)
- `retrieval.search.AtlasRetriever(dbs: Mapping[Catalog, pymongo.database.Database], embedder: Embedder)` implementing `Retriever`
- `pricing.stats.compute_price_stats(listings: list[Listing], judged: list[JudgedListing], basis: Literal["new", "used"]) -> PriceStats`
- `pricing.judge.judge_comparables(target: Listing, candidates: list[Listing], context: str | None, llm: ChatClient, *, model: str) -> list[JudgedListing]`
- `pricing.tool.price_stats(req: PriceStatsRequest, retriever: Retriever, llm: ChatClient, *, model: str) -> PriceStats`
- `partners.client.ShopifyCatalogClient(profile_url: str, http: httpx.Client | None = None)` implementing `PartnerCatalog`
- `partners.subagent.run_partner_search(history: list[dict], question: str, image: bytes | None, llm: ChatClient, catalog: PartnerCatalog, limits: PartnerLimits, *, model: str, judge: Callable[[Listing, list[Listing], str | None], list[JudgedListing]] | None = None) -> PartnerReport`

- [ ] **Step 1: Acceptance tests** (each starts with `skip_if_stub`), key assertions:
  - Catalogs: on `raw_2020_sample()`, every record validates; one record per unique product ID; the range row has `low < high`; the missing-price row has `price is None`; every price has `listed_year == 2020`; no `main_image_url` is a placeholder; the raw frame is unchanged afterwards (`pandas.testing.assert_frame_equal` against a copy); on `raw_2023_sample()` + manifest, `rating_count` comes from `rating_number` and `listed_year == 2023`; `render_document` is deterministic, contains the title, never contains the string `nan`, and changes when `fields` changes.
  - Retrieval (`atlas`): build both fixture catalogs into a fresh local database with `FakeEmbedder` and `render=simple_document`; `IndexStats.products` equals the fixture count; a text search returns `Hit`s sorted by score, at most `k`; `price_max` and `colors` filters hold for every hit; `sort="price_asc"` is ascending; default filters return only `project-2020`; a search with a fixture product's own image returns that product first; `get_products` round-trips IDs in order; `facets("color")` counts sum to the filtered total.
  - Pricing: `compute_price_stats` refuses with fewer than 3 kept listings (numbers `None`, `refused` set); never mixes `same_new` and `same_used`; median of [10, 20, 30, 40] is 25; `judge_comparables` with a `ScriptedLLM` reply labelling every candidate returns one `JudgedListing` per candidate, drops IDs it wasn't given, and raises `ValueError` above 50 candidates; `price_stats` with a `FixtureRetriever` over the fixture records and a `ScriptedLLM` that labels the fixture's comparable group `same_new` returns `count >= 3` with `lowest <= median <= highest`, and is refused when fewer than 3 are labelled `same_new`.
  - Partners: `run_partner_search` with a `ScriptedLLM` (one catalog search, then a final answer) and `FakePartnerCatalog` returns a report whose `query_understood` is non-empty, whose records all come from the catalog, with `catalog_calls <= limits.max_catalog_calls`; a script that keeps calling search stops at `max_catalog_calls`.
- [ ] **Step 2: `tools/progress.py`** runs `pytest tests/acceptance -q -rs` and prints, per area (`catalogs`, `retrieval`, `pricing`, `partners`, `platform`): passed, failed, `STUB:` skips (unfinished work), `NEEDS ATLAS-LOCAL` skips, and the seat's entry points still marked `@stub` (found by importing the seat modules and checking `is_stub` on their public names, so stubs without an acceptance test, like `ShopifyCatalogClient`, are counted too). `make progress [SEAT=cecilia|adi|kevin]`.
- [ ] **Step 3: Verify** `make test` → unit tests pass, every seat acceptance test skips with `STUB:`; `make test-atlas` → the platform smoke test passes, retrieval skips with `STUB:`; `make progress` shows each seat's stub count.
- [ ] **Step 4: Prove the tests bite:** temporarily remove `@stub` from one stub per seat and confirm its acceptance tests fail (not error at collection); restore.
- [ ] **Step 5: Lead commits** `Seat stubs, acceptance tests, progress report`.

---

## Data track (background jobs; scripts reviewed like tasks)

### Task D1: 2020 product list and photos

- `manifests/build_project_2020.py` → `manifests/project-2020.csv` (`product_id,source_row,main_image_url`), tests in `tests/unit/manifests/`. Photos: a private copy of the downloader, later moved to `tools/fetch_images.py`. Full download runs in the background into `data/images/project/` with `checksums.tsv` and `failures.tsv`.
- Later (Nguyen's call, 2026-12-07): once the download has run steadily and if Adi still hasn't accepted the invite, the downloader moves into the repo as `tools/fetch_images.py` and Adi's first mission changes to measuring and tuning it.
- Lead commits `Manifest: 2020 product list` after review.

### Task D2: 2023 selection

- `manifests/select_extended_2023.py`, reviewed by a fresh reviewer against ARCHITECTURE 4.2 and F19 before the full run. Full stream runs in the background (resumable per department). Outputs `manifests/extended-2023.csv`, `manifests/extended-2023-summary.json`, `data/raw/2023/extended-2023-raw.jsonl.gz`.
- Lead uploads the raw file as a private release asset: `gh release create data-2023-v1 data/raw/2023/extended-2023-raw.jsonl.gz --repo NguyenTran2002/ask-nack-shop --prerelease --title "2023 extended range raw records" --notes "Research use only. Never redistribute."`, then commits `Manifest: 2023 extended range`.

### Task D3: Color pass (after Task 2)

**Files:** `src/nackshop/enrichment/colors.py`, `tests/unit/enrichment/test_colors.py`; output `manifests/colors-project-2020.jsonl`.

**Interfaces:** `PROMPT_VERSION: str`; `build_messages(image: bytes, *, few_shot: bool) -> list[dict]`; `response_schema() -> dict` (strict JSON schema: `color_primary` and `color_secondary`, each one of the 16 colors or `null`); `classify(image: bytes, client: ChatClient, *, model: str, few_shot: bool) -> tuple[Color | None, Color | None]`; `run_color_pass(manifest: Path, images_dir: Path, out: Path, *, catalog: Catalog, model: str, few_shot: bool, workers: int = 2, limit: int | None = None) -> None` (resumable: skips IDs already in `out`; appends `ColorRecord` JSON lines; sorts the file by `product_id` at the end); CLI `uv run python -m nackshop.enrichment.colors --catalog project-2020 [--limit N] [--few-shot/--zero-shot]`. Client: `openai.OpenAI(base_url=f"{li_base_url}/v1", api_key=li_api_key)`; thinking off; Roar's settings from the GPU server's usage notes.

- [ ] Unit tests with a local fake client: schema rejects `"teal"`; a `null` primary forces a `null` secondary; resume skips done IDs; output rows validate as `ColorRecord`.
- [ ] **Few-shot check before the full run:** 40 products not used as examples; the agent judges each photo itself as the reference; report agreement for zero-shot vs few-shot and seconds per product. Few-shot stays only if it beats zero-shot (ARCHITECTURE 7.6).
- [ ] Full 2020 pass runs in the background; the lead commits the sorted table.

---

## Wave 3: verify and push

- [ ] `uv sync --locked && make lint test` green; `make test-atlas` green; `make progress` shows every seat's stubs as unfinished.
- [ ] A fresh reviewer reads the whole diff against this plan and ARCHITECTURE.md; fix what it finds.
- [ ] Push `main`; CI green (`gh run list --repo NguyenTran2002/ask-nack-shop --limit 2`).
- [ ] Update the lead's private notes.

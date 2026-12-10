"""Settings: keys, connection strings and paths, plus the database names.

Each field reads the environment variable of the same name in capitals (MONGO_URI_PROJECT,
VOYAGE_API_KEY, LI_BASE_URL, ...); `.env` in the working directory fills in anything the
environment doesn't set. A blank value (`KEY=`, as in `.env.example`) counts as not set. Keys and
connection strings are SecretStr: never print, log or commit them.
"""

from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

# Databases (ARCHITECTURE.md Section 6): the catalogs on clusters A and B, and live data on A.
DB_PROJECT = "adsp32027_project"
DB_EXTENDED = "adsp32027_extended"
DB_LIVE = "adsp32027_live"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", env_ignore_empty=True, extra="ignore"
    )

    # Atlas connection strings: cluster A (project catalog, live data), cluster B (extended range)
    mongo_uri_project: SecretStr | None = None
    mongo_uri_extended: SecretStr | None = None
    # Embeddings, the chat model, and Local Intelligence on Roar (home LAN only)
    voyage_api_key: SecretStr | None = None
    openrouter_api_key: SecretStr | None = None
    # The end-to-end eval's judge only (reports/agent/e2e_eval.py, F60): Claude through the
    # Anthropic API. The API and the agent never read it.
    anthropic_api_key: SecretStr | None = None
    li_api_key: SecretStr | None = None
    li_base_url: str = "http://192.168.1.89:8080"

    # Local data (git-ignored) and the local Atlas container (make up)
    data_dir: Path = Path("data")
    local_mongo_uri: str = "mongodb://localhost:27019/?directConnection=true"

    # Signs the conversation state token (any long random string)
    state_secret: SecretStr | None = None

    # Store search (F44). `auto`: Atlas once VOYAGE_API_KEY and MONGO_URI_PROJECT are set and the
    # Retrieval seat's code is real, else the fixture catalogs with a warning (on Cloud Run, where
    # K_SERVICE is set, `auto` means `atlas`); `atlas`: Atlas or refuse to start; `fixture`: the
    # fixture catalogs whatever is configured. Any other value fails here. Under Atlas the
    # project catalog's index must be built (else the API refuses to start); the extended range
    # may be missing (its searches then fail with a clear tool error).
    retriever: Literal["auto", "atlas", "fixture"] = "auto"
    # Each query embedding: seconds per attempt, and at most one retry, both inside the tool's
    # own budget (`tool_timeout_s`)
    voyage_query_timeout_s: float = Field(default=5.0, gt=0)
    voyage_query_retries: int = Field(default=1, ge=0, le=1)

    # The chat model and how OpenRouter routes it. The provider order is also sent as `only`:
    # zero-retention, fp8 endpoints that take a photo turn's many images (31 in one request under
    # `zdr`, December 9), fastest first, from two companies (F66): PrimeIntellect's fast tier (about
    # 280 output tokens/s, at twice the default tier's price), its default tier, its flex tier, then
    # Morph. Out: Venice (at most 3 images a prompt), Io Net (8), Featherless (13 to 22 s photo
    # steps), AkashML (no longer zero-retention). reports/agent/openrouter-providers.md has the
    # December 8 measurements.
    agent_model: str = "qwen/qwen4-35b-a3b"
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_provider_order: list[str] = [
        "primeintellect/fast",
        "primeintellect/fp8",
        "primeintellect/flex",
        "morph/fp8",
    ]
    openrouter_allow_fallbacks: bool = True
    openrouter_quantizations: list[str] = ["fp8", "bf16"]
    # Keeps forced-JSON calls off endpoints that lack `response_format`
    openrouter_require_parameters: bool = True
    agent_max_tokens: int = 8192
    agent_temperature: float | None = None
    agent_reasoning_effort: str | None = None
    model_timeout_s: float = 60.0
    # A fallback used only when a response carries no `usage.cost`: the most common provider rate
    # on OpenRouter's model page, checked 2026-12-08
    agent_price_in_per_mtok: float = 0.06
    agent_price_out_per_mtok: float = 0.36

    # Agent limits
    max_steps: int = Field(default=20, ge=1)
    tool_timeout_s: float = 15.0
    turn_timeout_s: float = 180.0
    # The partner follow-up's step cap (ge=1: a cap of 0 ends the turn without an answer)
    followup_max_steps: int = Field(default=6, ge=1)
    answer_repairs: int = Field(default=1, ge=0)
    record_text_chars: int = 2000

    # Product photos the model sees (`nackshop.agent.photos`): after a tool step that showed store
    # products, their main photos go to the model in one message. Listing reads (`get_products`)
    # at `photo_listing_px` on the long side, search hits as thumbnails at `photo_thumb_px` (the
    # first `photo_thumbs_per_search` hits of each search); per step at most `photo_listing_cap`
    # listing photos and `photo_thumb_cap` thumbnails, per turn at most `photo_turn_cap` in all.
    # Fetched server-side from the record's own photo URL, https on `photo_hosts` only, all of a
    # step's fetches within `photo_fetch_timeout_s`, each body at most `photo_max_bytes`, cached
    # in process (`photo_cache_entries` photos). `product_photos` false sends none.
    product_photos: bool = True
    photo_listing_px: int = Field(default=512, ge=64, le=1024)
    photo_thumb_px: int = Field(default=224, ge=64, le=512)
    photo_thumbs_per_search: int = Field(default=8, ge=0, le=50)
    photo_listing_cap: int = Field(default=6, ge=0, le=10)
    photo_thumb_cap: int = Field(default=12, ge=0, le=50)
    photo_turn_cap: int = Field(default=30, ge=0, le=60)
    photo_fetch_timeout_s: float = Field(default=3.0, gt=0, le=10)
    photo_max_bytes: int = Field(default=2_000_000, gt=0)
    photo_cache_entries: int = Field(default=2048, ge=0)
    photo_hosts: list[str] = ["images-na.ssl-images-amazon.com", "m.media-amazon.com"]

    # Model-derived color tables, read at startup to fill product cards
    color_tables: list[Path] = [
        Path("manifests/colors-project-2020.jsonl"),
        Path("manifests/colors-extended-2023.jsonl"),
    ]

    # Partners
    max_partner_runs: int = 5  # per conversation
    partner_profile_url: str | None = None

    # API limits
    max_message_chars: int = 2000
    max_history: int = 20
    max_history_chars: int = 40_000
    max_photo_bytes: int = 5_000_000
    max_photo_pixels: int = 16_000_000  # Voyage's documented limit
    max_photo_side_px: int = 4096  # a refusal; `photo_max_side_px` is the resize target
    photo_max_side_px: int = 1024
    max_state_bytes: int = 1_048_576  # 1 MiB; worst case (5 runs x 50 + 20-line cart) is ~415 KB
    max_request_bytes: int = 8_000_000
    rate_per_minute: int = 20
    rate_per_ten_minutes: int = 100
    rate_per_hour: int = 200
    rate_per_day: int = 600
    # The product detail route's own per-client limits (`GET /api/products/...`), counted apart
    # from the chat limits above and sized for a shopper opening products one after another (each
    # view is one request; the web client keeps what it read).
    detail_rate_per_minute: int = Field(default=60, ge=1)
    detail_rate_per_hour: int = Field(default=600, ge=1)
    detail_rate_per_day: int = Field(default=2000, ge=1)
    daily_budget_usd: float = 5.0
    weekly_budget_usd: float = 10.0
    monthly_budget_usd: float = 15.0
    budget_refresh_s: int = 60
    cors_origins: str = "http://localhost:8080,http://127.0.0.1:8080,http://localhost:5173"
    timezone: str = "America/Chicago"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def today(self) -> date:
        """Today's date in `timezone`."""
        return datetime.now(ZoneInfo(self.timezone)).date()


@lru_cache
def get_settings() -> Settings:
    return Settings()

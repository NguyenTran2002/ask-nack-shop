"""Settings: keys, connection strings and paths, plus the database names.

Each field reads the environment variable of the same name in capitals (MONGO_URI_PROJECT,
VOYAGE_API_KEY, LI_BASE_URL, ...); `.env` in the working directory fills in anything the
environment doesn't set. A blank value (`KEY=`, as in `.env.example`) counts as not set. Keys and
connection strings are SecretStr: never print, log or commit them.
"""

from functools import lru_cache
from pathlib import Path

from pydantic import SecretStr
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
    li_api_key: SecretStr | None = None
    li_base_url: str = "http://192.168.1.89:8080"

    # Local data (git-ignored) and the local Atlas container (make up)
    data_dir: Path = Path("data")
    local_mongo_uri: str = "mongodb://localhost:27019/?directConnection=true"


@lru_cache
def get_settings() -> Settings:
    return Settings()

"""Settings: defaults, environment overrides, blank values, secrets, database names."""

from pathlib import Path

from pydantic import SecretStr

from nackshop.config import DB_EXTENDED, DB_LIVE, DB_PROJECT, Settings, get_settings

KEYS = (
    "mongo_uri_project",
    "mongo_uri_extended",
    "voyage_api_key",
    "openrouter_api_key",
    "li_api_key",
)


def test_defaults(monkeypatch):
    for var in ("LI_BASE_URL", "DATA_DIR", "LOCAL_MONGO_URI"):
        monkeypatch.delenv(var, raising=False)
    s = Settings()
    assert s.li_base_url == "http://192.168.1.89:8080"
    assert s.data_dir == Path("data")
    assert s.local_mongo_uri == "mongodb://localhost:27019/?directConnection=true"
    assert all(getattr(s, key) is None for key in KEYS)


def test_env_overrides_li_base_url(monkeypatch):
    monkeypatch.setenv("LI_BASE_URL", "http://127.0.0.1:9999")
    assert get_settings().li_base_url == "http://127.0.0.1:9999"


def test_keys_are_secret(monkeypatch):
    monkeypatch.setenv("VOYAGE_API_KEY", "pa-not-a-real-key")
    s = Settings()
    assert isinstance(s.voyage_api_key, SecretStr)
    assert s.voyage_api_key.get_secret_value() == "pa-not-a-real-key"
    assert "pa-not-a-real-key" not in repr(s)


def test_blank_values_mean_unset(tmp_path, monkeypatch):
    # A .env copied from .env.example has `KEY=` lines: they mean "not set", not an empty secret.
    monkeypatch.delenv("LI_BASE_URL", raising=False)
    env = tmp_path / ".env"
    env.write_text("VOYAGE_API_KEY=\nMONGO_URI_PROJECT=\nLI_BASE_URL=\n")
    s = Settings(_env_file=env)
    assert s.voyage_api_key is None
    assert s.mongo_uri_project is None
    assert s.li_base_url == "http://192.168.1.89:8080"


def test_get_settings_is_cached():
    assert get_settings() is get_settings()


def test_database_names():
    assert DB_PROJECT == "adsp32027_project"
    assert DB_EXTENDED == "adsp32027_extended"
    assert DB_LIVE == "adsp32027_live"

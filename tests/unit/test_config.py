"""Settings: defaults, environment overrides, blank values, secrets, database names."""

from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from nackshop.config import DB_EXTENDED, DB_LIVE, DB_PROJECT, Settings, get_settings

KEYS = (
    "mongo_uri_project",
    "mongo_uri_extended",
    "voyage_api_key",
    "openrouter_api_key",
    "anthropic_api_key",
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


def test_agent_and_api_defaults():
    s = Settings()
    assert s.agent_model == "qwen/qwen4-35b-a3b" and s.max_steps == 20
    assert (s.rate_per_minute, s.rate_per_ten_minutes, s.rate_per_hour) == (20, 100, 200)
    assert (s.daily_budget_usd, s.weekly_budget_usd, s.monthly_budget_usd) == (5.0, 10.0, 15.0)
    assert (s.max_message_chars, s.max_history) == (2000, 21)  # 10 earlier turns + this one
    assert s.state_secret is None  # hidden in tests


def test_routing_and_limit_defaults():
    s = Settings()
    # Image-capable zero-retention endpoints only, fastest first, two companies (F66): no Venice.
    assert s.openrouter_provider_order == [
        "primeintellect/fast",
        "primeintellect/fp8",
        "primeintellect/flex",
        "morph/fp8",
    ]
    assert s.openrouter_quantizations == ["fp8", "bf16"]
    assert s.openrouter_require_parameters and s.openrouter_allow_fallbacks
    assert (s.agent_max_tokens, s.model_timeout_s) == (8192, 60.0)
    assert (s.agent_temperature, s.agent_reasoning_effort) == (None, None)
    assert (s.agent_price_in_per_mtok, s.agent_price_out_per_mtok) == (0.06, 0.36)
    assert (s.tool_timeout_s, s.turn_timeout_s) == (15.0, 180.0)
    assert (s.answer_repairs, s.record_text_chars, s.max_partner_runs) == (1, 2000, 5)
    assert s.partner_profile_url is None
    assert (s.max_history_chars, s.max_photo_bytes) == (60_000, 5_000_000)
    assert (s.max_photo_pixels, s.max_photo_side_px, s.photo_max_side_px) == (
        16_000_000,
        4096,
        1024,
    )
    assert (s.max_state_bytes, s.max_request_bytes) == (1_048_576, 16_000_000)
    # Carried tool results (F77): 10 earlier turns, 30 images a request, 250,000 characters of
    # re-fed text, records to 64 KiB.
    assert (s.carry_tool_results, s.carried_turns, s.request_image_cap) == (True, 10, 30)
    assert (s.carried_text_chars, s.max_record_bytes) == (250_000, 65_536)

    assert (s.rate_per_day, s.budget_refresh_s) == (600, 60)
    assert (s.detail_rate_per_minute, s.detail_rate_per_hour, s.detail_rate_per_day) == (
        60,
        600,
        2000,
    )
    assert s.timezone == "America/Chicago"


def test_the_history_limit_holds_the_carried_turns():
    Settings(carried_turns=10, max_history=21)
    Settings(carried_turns=3, max_history=7)
    for turns, history in ((10, 20), (11, 21), (1, 2)):
        with pytest.raises(ValidationError, match="max_history"):
            Settings(carried_turns=turns, max_history=history)


def test_detail_rate_limits_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("DETAIL_RATE_PER_MINUTE", "30")
    monkeypatch.setenv("DETAIL_RATE_PER_DAY", "500")
    s = Settings()
    assert (s.detail_rate_per_minute, s.detail_rate_per_hour, s.detail_rate_per_day) == (
        30,
        600,
        500,
    )
    monkeypatch.setenv("DETAIL_RATE_PER_HOUR", "0")
    with pytest.raises(ValidationError):
        Settings()


def test_state_secret_is_secret(monkeypatch):
    monkeypatch.setenv("STATE_SECRET", "not-a-real-secret")
    s = Settings()
    assert isinstance(s.state_secret, SecretStr)
    assert "not-a-real-secret" not in repr(s)


def test_cors_origin_list_splits_and_trims(monkeypatch):
    monkeypatch.setenv("CORS_ORIGINS", " http://a.test ,http://b.test,, ")
    assert Settings().cors_origin_list == ["http://a.test", "http://b.test"]
    monkeypatch.delenv("CORS_ORIGINS")
    assert "http://localhost:5173" in Settings().cors_origin_list


def test_today_is_a_date_in_the_settings_timezone(monkeypatch):
    monkeypatch.setenv("TIMEZONE", "Pacific/Kiritimati")
    kiritimati = Settings().today()
    monkeypatch.setenv("TIMEZONE", "Pacific/Pago_Pago")
    assert (kiritimati - Settings().today()).days in (1, 2)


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


def test_agent_limits_are_bounded():
    with pytest.raises(ValidationError):
        Settings(max_steps=0)
    with pytest.raises(ValidationError):
        Settings(answer_repairs=-1)
    assert Settings(max_steps=1, answer_repairs=0).answer_repairs == 0


def test_checkout_defaults():
    s = Settings()
    assert s.followup_max_steps == 6
    assert s.color_tables == [
        Path("manifests/colors-project-2020.jsonl"),
        Path("manifests/colors-extended-2023.jsonl"),
    ]
    with pytest.raises(ValidationError):
        Settings(followup_max_steps=0)


def test_retriever_and_query_embedding_defaults(monkeypatch):
    s = Settings()
    assert s.retriever == "auto"
    assert (s.voyage_query_timeout_s, s.voyage_query_retries) == (5.0, 1)
    monkeypatch.setenv("RETRIEVER", "fixture")
    assert Settings().retriever == "fixture"
    monkeypatch.setenv("RETRIEVER", "")  # blank, as in .env.example: the default
    assert Settings().retriever == "auto"


@pytest.mark.parametrize(
    "bad",
    [{"retriever": "mongo"}, {"voyage_query_retries": 2}, {"voyage_query_timeout_s": 0}],
)
def test_retriever_settings_refuse_bad_values(bad):
    with pytest.raises(ValidationError):
        Settings(**bad)


@pytest.mark.parametrize("value", ["Atlas", "atlass", "on"])
def test_an_unrecognised_retriever_fails_at_settings_load(monkeypatch, value):
    monkeypatch.setenv("RETRIEVER", value)
    with pytest.raises(ValidationError, match="retriever"):
        Settings()

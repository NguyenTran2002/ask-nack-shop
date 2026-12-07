"""The test guards in tests/conftest.py: no network, no real keys, local Atlas only for `atlas`."""

import socket

import pytest

from nackshop.config import Settings, get_settings


def test_internet_is_blocked():
    with pytest.raises(RuntimeError, match="network access is disabled"):
        socket.create_connection(("example.com", 443), timeout=1)


def test_localhost_is_blocked_without_atlas_marker():
    with socket.socket() as sock, pytest.raises(RuntimeError, match="network access is disabled"):
        sock.connect(("127.0.0.1", 27019))


def test_keys_are_hidden(monkeypatch):
    assert get_settings().openrouter_api_key is None


def test_dotenv_is_ignored(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("OPENROUTER_API_KEY=sk-or-fake\n")
    monkeypatch.chdir(tmp_path)
    assert get_settings().openrouter_api_key is None
    # The same file is read when asked for explicitly, so the guard is what hides it.
    assert Settings(_env_file=env).openrouter_api_key is not None


@pytest.mark.atlas
def test_atlas_marker_still_blocks_other_hosts():
    with pytest.raises(RuntimeError, match="network access is disabled"):
        socket.create_connection(("example.com", 443), timeout=1)


@pytest.mark.atlas
def test_atlas_marker_allows_local_atlas_only():
    from pymongo import MongoClient

    client = MongoClient(Settings().local_mongo_uri, serverSelectionTimeoutMS=2000)
    try:
        assert client.admin.command("ping")["ok"] == 1
    finally:
        client.close()
    with socket.socket() as sock, pytest.raises(RuntimeError, match="network access is disabled"):
        sock.connect(("1.1.1.1", 443))

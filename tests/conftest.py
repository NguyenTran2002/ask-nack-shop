"""Shared test setup. Tests never touch the network (sockets are blocked) and never see real
keys (no .env, key variables removed), so no test can make a paid call.

The one exception: tests marked `atlas` may connect to this machine (localhost, 127.0.0.1, ::1)
to reach the local Atlas container, and skip when it doesn't answer (`make up` starts it). Every
other host stays blocked for them too.
"""

import functools
import socket

import pytest

from nackshop.config import Settings, get_settings

KEY_VARS = (
    "MONGO_URI_PROJECT",
    "MONGO_URI_EXTENDED",
    "VOYAGE_API_KEY",
    "OPENROUTER_API_KEY",
    "LI_API_KEY",
)
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
NEEDS_ATLAS = "NEEDS ATLAS-LOCAL: run make up"


@pytest.fixture(autouse=True)
def _no_keys(monkeypatch):
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    for var in KEY_VARS:
        monkeypatch.delenv(var, raising=False)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_create_connection = socket.create_connection


def _is_local(address) -> bool:
    return isinstance(address, tuple) and bool(address) and address[0] in LOCAL_HOSTS


def _blocked(address) -> RuntimeError:
    return RuntimeError(f"network access is disabled in tests (tried {address!r})")


def _guards(allow_local: bool):
    """Replacements for socket.connect, connect_ex and create_connection. Unix sockets always
    pass; local hosts pass only when `allow_local`."""

    def allowed(sock, address) -> bool:
        return (sock is not None and sock.family == socket.AF_UNIX) or (
            allow_local and _is_local(address)
        )

    def connect(self, address):
        if allowed(self, address):
            return _real_connect(self, address)
        raise _blocked(address)

    def connect_ex(self, address):
        if allowed(self, address):
            return _real_connect_ex(self, address)
        raise _blocked(address)

    def create_connection(address, *args, **kwargs):
        if allowed(None, address):
            return _real_create_connection(address, *args, **kwargs)
        raise _blocked(address)

    return connect, connect_ex, create_connection


@functools.cache
def _atlas_answers(uri: str) -> bool:
    """Whether the local Atlas container answers a ping within 2 s (checked once per run)."""
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError

    client = MongoClient(uri, serverSelectionTimeoutMS=2000, connectTimeoutMS=2000)
    try:
        client.admin.command("ping")
        return True
    except PyMongoError:
        return False
    finally:
        client.close()


@pytest.fixture(autouse=True)
def _no_network(request, monkeypatch, _no_keys):
    allow_local = request.node.get_closest_marker("atlas") is not None
    connect, connect_ex, create_connection = _guards(allow_local)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    monkeypatch.setattr(socket, "create_connection", create_connection)
    # Settings() rather than get_settings(): a cached copy would hide a test's own setenv.
    if allow_local and not _atlas_answers(Settings().local_mongo_uri):
        pytest.skip(NEEDS_ATLAS)

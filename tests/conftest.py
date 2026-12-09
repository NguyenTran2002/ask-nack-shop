"""Shared test setup. No test can see a real key or reach the network, so none can make a paid
call. The guards go in once, before collection (`pytest_configure`), so they also cover
import-time code and session- or module-scoped fixtures: the key variables are removed, `.env` is
not read, and sockets can't connect.

The one exception: tests marked `atlas` may connect to this machine (localhost, 127.0.0.1, ::1) to
reach the local Atlas container, and so may every fixture they set up, through its teardown, at
any scope. Nothing else gets that allowance. When the container doesn't answer, every `atlas` test
skips with `NEEDS ATLAS-LOCAL: run make up` before any of its fixtures runs.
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
    "ANTHROPIC_API_KEY",
    "LI_API_KEY",
    "STATE_SECRET",
)
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
NEEDS_ATLAS = "NEEDS ATLAS-LOCAL: run make up"

_real_connect = socket.socket.connect
_real_connect_ex = socket.socket.connect_ex
_real_create_connection = socket.create_connection
_session_patch = pytest.StashKey[pytest.MonkeyPatch]()

# True while an `atlas` test runs, and while a fixture set up for one tears down.
_allow_local = False


def _allowed(sock, address) -> bool:
    if sock is not None and sock.family == socket.AF_UNIX:
        return True
    is_local = isinstance(address, tuple) and bool(address) and address[0] in LOCAL_HOSTS
    return _allow_local and is_local


def _blocked(address) -> RuntimeError:
    return RuntimeError(f"network access is disabled in tests (tried {address!r})")


def _connect(self, address):
    if not _allowed(self, address):
        raise _blocked(address)
    return _real_connect(self, address)


def _connect_ex(self, address):
    if not _allowed(self, address):
        raise _blocked(address)
    return _real_connect_ex(self, address)


def _create_connection(address, *args, **kwargs):
    if not _allowed(None, address):
        raise _blocked(address)
    return _real_create_connection(address, *args, **kwargs)


def pytest_configure(config):
    mp = config.stash[_session_patch] = pytest.MonkeyPatch()
    mp.setitem(Settings.model_config, "env_file", None)
    for var in KEY_VARS:
        mp.delenv(var, raising=False)
    mp.setattr(socket.socket, "connect", _connect)
    mp.setattr(socket.socket, "connect_ex", _connect_ex)
    mp.setattr(socket, "create_connection", _create_connection)
    get_settings.cache_clear()
    # A plugin object, not conftest hooks: pytest applies a conftest's hooks only to nodes under
    # its folder, and the Session (which owns session-scoped fixtures) sits above tests/.
    config.pluginmanager.register(_LocalAllowance(), "nackshop-local-allowance")


def pytest_unconfigure(config):
    config.stash[_session_patch].undo()
    get_settings.cache_clear()


@functools.cache
def _atlas_answers(uri: str) -> bool:
    """Whether the local Atlas container answers a ping within 2 s (checked once per run)."""
    global _allow_local
    from pymongo import MongoClient
    from pymongo.errors import PyMongoError

    previous, _allow_local = _allow_local, True
    client = MongoClient(uri, serverSelectionTimeoutMS=2000, connectTimeoutMS=2000)
    try:
        client.admin.command("ping")
        return True
    except PyMongoError:
        return False
    finally:
        client.close()
        _allow_local = previous


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    """Mark every selected `atlas` test to skip when local Atlas is down. The skip plugin then
    skips it before its fixtures run, whatever their scope."""
    atlas = [item for item in items if item.get_closest_marker("atlas")]
    if atlas and not _atlas_answers(Settings().local_mongo_uri):
        for item in atlas:
            item.add_marker(pytest.mark.skip(reason=NEEDS_ATLAS))


class _LocalAllowance:
    """Sets `_allow_local` for each test, and for each fixture's teardown."""

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_setup(self, item):
        global _allow_local
        _allow_local = item.get_closest_marker("atlas") is not None

    @pytest.hookimpl(wrapper=True)
    def pytest_runtest_teardown(self, item, nextitem):
        global _allow_local
        try:
            return (yield)
        finally:
            _allow_local = False

    @pytest.hookimpl(wrapper=True)
    def pytest_fixture_setup(self, fixturedef, request):
        """A fixture tears down with the allowance it was set up with: a module or session fixture
        built for an `atlas` test still reaches localhost when the last test before its teardown
        is unmarked, and a fixture built for an unmarked test can't, even when an `atlas` test's
        teardown finalizes it."""
        allowed_at_setup = _allow_local
        saved: list[bool] = []

        def before_teardown():
            global _allow_local
            saved.append(_allow_local)
            _allow_local = allowed_at_setup

        def after_teardown():
            global _allow_local
            if saved:
                _allow_local = saved.pop()

        # Finalizers run last in, first out: before_teardown, the fixture's own, after_teardown.
        fixturedef.addfinalizer(after_teardown)
        result = yield
        fixturedef.addfinalizer(before_teardown)
        return result


@pytest.fixture(autouse=True)
def _no_keys():
    """Keys are hidden for the whole run (pytest_configure). This drops any Settings an earlier
    test cached, so each test reads the environment it sets."""
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture(autouse=True)
def _no_network():
    """Sockets are guarded for the whole run (pytest_configure). This checks that no earlier test
    or library has put the real functions back."""
    assert socket.socket.connect is _connect, "the socket guard was removed"
    assert socket.create_connection is _create_connection, "the socket guard was removed"

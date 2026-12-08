"""The test guards in tests/conftest.py: no network, no real keys, local Atlas only for `atlas`.

The scope tests at the end run an inner pytest, in a subprocess, with a copy of the real
conftest: a clean process where fake keys really are set, so they show what the guards hide."""

import os
import socket
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from nackshop.config import Settings, get_settings

CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"


def _connect_error(address) -> Exception | None:
    """What a connection attempt raises (None if it connected)."""
    try:
        socket.create_connection(address, timeout=1).close()
    except Exception as e:
        return e
    return None


IMPORT_TIME_ERROR = _connect_error(("127.0.0.1", 9))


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


def test_import_time_code_cannot_open_a_socket():
    assert isinstance(IMPORT_TIME_ERROR, RuntimeError)


@pytest.fixture(scope="session")
def session_connect_errors():
    with socket.socket() as sock:
        try:
            sock.connect(("127.0.0.1", 9))
            raw = None
        except Exception as e:
            raw = e
    return _connect_error(("127.0.0.1", 9)), raw


def test_session_fixture_cannot_open_a_socket(session_connect_errors):
    assert all(isinstance(e, RuntimeError) for e in session_connect_errors)


# Inner pytest runs (subprocess) ---------------------------------------------------------------

INNER_INI = """\
[pytest]
addopts = -p no:cacheprovider --strict-markers --import-mode=importlib
markers =
    atlas: local Atlas only
"""

PRELUDE = """\
import socket

import pytest


def reach(address):
    try:
        socket.create_connection(address, timeout=1).close()
    except RuntimeError:
        return "blocked"
    return "connected"


@pytest.fixture(scope="module")
def server():
    srv = socket.create_server(("127.0.0.1", 0))
    yield srv.getsockname()
    srv.close()
"""


def _inner_pytest(
    tmp_path, files: dict[str, str], *, env=None, atlas_up=False, prelude=""
) -> tuple[int, str]:
    """Run pytest on `files` (each after `prelude`) with the real conftest, laid out like the repo:
    pytest.ini at the root (cwd), conftest.py and the tests in tests/. `atlas_up` fakes only the
    Atlas ping; every guard is the real code."""
    conftest = CONFTEST.read_text()
    if atlas_up:
        conftest += "\n_atlas_answers = lambda uri: True  # local Atlas 'answers' in this run\n"
    (tmp_path / "pytest.ini").write_text(INNER_INI)
    tests = tmp_path / "tests"
    tests.mkdir()
    (tests / "conftest.py").write_text(conftest)
    for name, code in files.items():
        (tests / name).write_text(prelude + textwrap.dedent(code))
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rs", *(f"tests/{name}" for name in files)],
        cwd=tmp_path,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **(env or {})},
        capture_output=True,
        text=True,
        timeout=120,
    )
    return result.returncode, result.stdout + result.stderr


def test_keys_and_sockets_are_guarded_from_import_time_on(tmp_path):
    (tmp_path / ".env").write_text("VOYAGE_API_KEY=pa-fake-from-dotenv\n")
    test = """
        import os
        import socket

        import pytest

        from nackshop.config import Settings


        def seen():
            try:
                socket.create_connection(("127.0.0.1", 9), timeout=1).close()
                net = "connected"
            except RuntimeError:
                net = "blocked"
            except OSError:
                net = "reached a real socket"
            s = Settings()
            return os.environ.get("OPENROUTER_API_KEY"), s.openrouter_api_key, s.voyage_api_key, net


        AT_IMPORT = seen()


        @pytest.fixture(scope="session")
        def at_session():
            return seen()


        @pytest.fixture(scope="module")
        def at_module():
            return seen()


        def test_nothing_leaks(at_session, at_module):
            hidden = (None, None, None, "blocked")
            assert AT_IMPORT == hidden
            assert at_session == hidden
            assert at_module == hidden
        """
    code, out = _inner_pytest(
        tmp_path, {"test_inner.py": test}, env={"OPENROUTER_API_KEY": "sk-or-fake-from-env"}
    )
    assert code == 0, out
    assert "1 passed" in out


def test_atlas_fixtures_reach_localhost_at_any_scope_and_nothing_else_does(tmp_path):
    # The run's last test is unmarked: the module and session fixtures built for an atlas test
    # still reach localhost when they tear down after it.
    last_unmarked = """
        @pytest.fixture(scope="module")
        def built_index(server):  # like a module fixture that builds an index in local Atlas
            assert reach(server) == "connected"
            assert reach(("1.1.1.1", 443)) == "blocked"
            yield server
            assert reach(server) == "connected"


        @pytest.fixture(scope="session")
        def shared_db():  # like a session fixture holding one local Atlas database for the run
            srv = socket.create_server(("127.0.0.1", 0))
            assert reach(srv.getsockname()) == "connected"
            yield
            assert reach(srv.getsockname()) == "connected"
            srv.close()


        @pytest.mark.atlas
        def test_atlas_first(built_index, shared_db):
            assert reach(built_index) == "connected"
            assert reach(("example.com", 443)) == "blocked"


        def test_unmarked_last(built_index):
            assert reach(built_index) == "blocked"
        """
    # The module's last test is marked: a module fixture built for an unmarked test gets no
    # allowance when the atlas test's teardown finalizes it.
    last_marked = """
        @pytest.fixture(scope="module")
        def unmarked_fixture(server):
            assert reach(server) == "blocked"
            yield server
            assert reach(server) == "blocked"


        def test_unmarked_first(unmarked_fixture):
            assert reach(unmarked_fixture) == "blocked"


        @pytest.mark.atlas
        def test_atlas_last(server):
            assert reach(server) == "connected"
        """
    # Run in this order, so the whole run ends with test_unmarked_last.
    files = {"test_last_marked.py": last_marked, "test_last_unmarked.py": last_unmarked}
    code, out = _inner_pytest(tmp_path, files, atlas_up=True, prelude=PRELUDE)
    assert code == 0, out
    assert "4 passed" in out


def test_atlas_tests_skip_before_their_module_fixture_runs_when_atlas_is_down(tmp_path):
    with socket.socket() as sock:  # a local port with nothing listening (bind only, no connect)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    test = """
        import pytest
        from pymongo import MongoClient

        from nackshop.config import Settings

        pytestmark = pytest.mark.atlas


        @pytest.fixture(scope="module")
        def local_db():
            client = MongoClient(Settings().local_mongo_uri, serverSelectionTimeoutMS=1000)
            client.admin.command("ping")  # errors if this fixture ever runs
            yield client
            client.close()


        def test_one(local_db):
            pass


        def test_two(local_db):
            pass
        """
    env = {"LOCAL_MONGO_URI": f"mongodb://127.0.0.1:{port}/?directConnection=true"}
    code, out = _inner_pytest(tmp_path, {"test_inner.py": test}, env=env)
    assert code == 0, out
    assert "2 skipped" in out
    assert "SKIPPED [2] tests/test_inner.py: NEEDS ATLAS-LOCAL: run make up" in out, out

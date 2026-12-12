"""Tests for docker/deploy.py, the Cloud Run deploy (docs/deploy.md).

- The deploy.env check never shows a value or a line's content.
- RETRIEVER must be atlas.
- Only a clean main equal to origin/main deploys.
- gcloud runs with its logging off, and gets the settings only through a private temporary file.
- A blocked or dry-run deploy runs no gcloud.
- The web image carries the film when ../presentation can build it, and says so loudly when not.
- A web deploy updates the API's CORS_ORIGINS only when the web service's URLs changed (or --cors).
- `local` builds the same image with docker and runs it on this machine.

No network: gcloud and docker are a fake subprocess, the film's build is a fake, and the git tests
use local repositories in tmp_path.
"""

import importlib.util
import json
import os
import stat
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "docker" / "deploy.py"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


# deploy.py imports film.py from its own folder (the script's folder is on sys.path when it runs).
_load("film", SCRIPT.parent / "film.py")
d = _load("flow_deploy", SCRIPT)

# Every secret holds "sentinel", which must never reach any output.
SECRETS = {
    "MONGO_URI_PROJECT": "mongodb+srv://api:pw-sentinel-a@cluster-a.example.invalid/",
    "MONGO_URI_EXTENDED": "mongodb+srv://api:pw-sentinel-b@cluster-b.example.invalid/",
    "VOYAGE_API_KEY": "voyage-sentinel-c",
    "OPENROUTER_API_KEY": "openrouter-sentinel-d",
    "STATE_SECRET": "state-sentinel-e-0123456789abcdef0123456789abcdef",
}
GOOD = {
    "GCP_PROJECT": "flow-test-123",
    "GCP_REGION": "us-central1",
    "API_SERVICE": "flow-api",
    "WEB_SERVICE": "flow-web",
    "ARTIFACT_REPO": "flow",
    "RUN_SERVICE_ACCOUNT": "flow-run@flow-test-123.iam.gserviceaccount.com",
    "RETRIEVER": "atlas",
    **SECRETS,
    "PARTNER_PROFILE_URL": "https://flow-web-1.us-central1.run.app/ucp/agent-profile.json",
    "CORS_ORIGINS": "https://shop.example.invalid",
}
PROJECT_NUMBER = "123456789012"
WEB_URL = f"https://flow-web-{PROJECT_NUMBER}.us-central1.run.app"


def write_env(tmp_path: Path, values: dict[str, str], *lines: str) -> Path:
    path = tmp_path / "deploy.env"
    body = [f"{name}={value}" for name, value in values.items()] + list(lines)
    path.write_text("\n".join(body) + "\n")
    path.chmod(0o600)
    return path


def no_sentinel(*texts: str) -> bool:
    return all("sentinel" not in text.lower() for text in texts)


@pytest.fixture
def f44(monkeypatch):
    """The checks as they run once F44's RETRIEVER setting is on main, whether or not it is yet."""
    real = d.settings_names
    monkeypatch.setattr(d, "settings_names", lambda: real() | {"RETRIEVER"})


# --- 1. The check never shows a value ----------------------------------------------------------


def test_the_check_lists_every_problem_and_never_shows_a_value(f44, tmp_path, capsys):
    values = {
        **{k: GOOD[k] for k in d.DEPLOY_NAMES},
        "RETRIEVER": "atlas",
        "MONGO_URI_PROJECT": "http://api:pw-sentinel-1@cluster-a.example.invalid/",
        "MONGO_URI_EXTENDED": "mongodb://api:pw-sentinel-2@localhost:27019/",
        "VOYAGE_API_KEY": "voyage-sentinel-3",
        "OPENROUTER_API_KEY": "",
        "STATE_SECRET": "short-sentinel-4",
        "PARTNER_PROFILE_URL": "https://user:pw-sentinel-5@flow-web.example.invalid/p.json",
        "CORS_ORIGINS": "https://sentinel-6.example.invalid/shop/",
        "DAILY_BUDGET_USD": "sentinel-7",
    }
    lines = ("sk-or-v1-sentinel-8", "OPENROUTER_API_KEY: sentinel-9", "lower_sentinel=10")
    path = write_env(tmp_path, values, *lines)
    n = len(values)

    assert d.main(["check", "--env-file", str(path)]) == 1
    out, err = capsys.readouterr()

    assert no_sentinel(out, err)
    for expected in (
        "MONGO_URI_PROJECT must start with mongodb+srv://",
        "MONGO_URI_EXTENDED points at this machine",
        "OPENROUTER_API_KEY has no value",
        "STATE_SECRET is shorter than 32 characters",
        "PARTNER_PROFILE_URL: profile_url must be an HTTPS URL without credentials",
        "CORS_ORIGINS holds an entry that isn't an origin",
        "DAILY_BUDGET_USD: Input should be a valid number",
        f"line {n + 1} has no '='",
        f"line {n + 2} isn't NAME=value",
        f"line {n + 3} isn't NAME=value",
    ):
        assert expected in err, expected


def test_a_list_setting_that_doesnt_parse_is_a_problem_not_a_crash(f44, tmp_path, capsys):
    path = write_env(tmp_path, {**GOOD, "OPENROUTER_PROVIDER_ORDER": "sentinel-list"})

    assert d.main(["check", "--env-file", str(path)]) == 1
    out, err = capsys.readouterr()
    assert "OPENROUTER_PROVIDER_ORDER doesn't parse" in err
    assert no_sentinel(out, err)


def test_a_key_pasted_on_its_own_line_is_never_shown(f44, tmp_path, capsys):
    """A newline slipped into a paste: the key lands on a line of its own, without a name. Even a
    key shaped like a name stays hidden."""
    values = {**GOOD, "OPENROUTER_API_KEY": ""}
    path = write_env(tmp_path, values, "sk-or-v1-0123fakekeysentinel9876", "FAKEKEYSENTINEL0123")

    assert d.main(["check", "--env-file", str(path)]) == 1
    out, err = capsys.readouterr()

    assert "fakekey" not in (out + err).lower()
    assert no_sentinel(out, err)
    assert f"line {len(values) + 1} has no '='" in err
    assert f"line {len(values) + 2} has no '='" in err
    assert "OPENROUTER_API_KEY has no value" in err


def test_a_complete_env_is_ready(f44, tmp_path, capsys):
    path = write_env(tmp_path, GOOD)

    assert d.main(["check", "--env-file", str(path)]) == 0
    out, err = capsys.readouterr()
    assert "deploy.env is ready." in out
    assert no_sentinel(out, err)


# --- 2. RETRIEVER ----------------------------------------------------------------------------


@pytest.mark.parametrize("retriever", [None, "fixture", "auto", "Atlas"])
def test_retriever_must_be_atlas(f44, tmp_path, capsys, retriever):
    values = {k: v for k, v in GOOD.items() if k != "RETRIEVER"}
    if retriever is not None:
        values["RETRIEVER"] = retriever

    assert d.main(["check", "--env-file", str(write_env(tmp_path, values))]) == 1
    err = capsys.readouterr().err
    message = "RETRIEVER has no value" if retriever is None else "RETRIEVER must be atlas"
    assert message in err


def test_a_checkout_without_f44_is_refused(monkeypatch, tmp_path, capsys):
    real = d.settings_names
    monkeypatch.setattr(d, "settings_names", lambda: real() - {"RETRIEVER"})

    assert d.main(["check", "--env-file", str(write_env(tmp_path, GOOD))]) == 1
    assert "no RETRIEVER setting (F44 not applied yet)" in capsys.readouterr().err


# --- 3. The tree: only a clean main equal to origin/main ----------------------------------------

GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}


def git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True, capture_output=True)


def commit(cwd: Path, text: str) -> None:
    (cwd / "app.txt").write_text(text)
    git(cwd, "add", "app.txt")
    git(cwd, "commit", "-q", "-m", text)


@pytest.fixture
def repo(tmp_path) -> Path:
    """A clone whose main equals origin/main (a bare repository in tmp_path)."""
    origin, work = tmp_path / "origin.git", tmp_path / "work"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(origin))
    work.mkdir()
    git(work, "init", "-q", "-b", "main")
    commit(work, "v1")
    git(work, "remote", "add", "origin", str(origin))
    git(work, "push", "-q", "-u", "origin", "main")
    return work


def problems(work: Path, context=("app.txt",)) -> list[str]:
    return d.tree_problems(fetch=True, root=work, context=context)


def test_a_clean_main_equal_to_origin_main_passes(repo):
    assert problems(repo) == []


def test_behind_origin_main_is_refused(repo, tmp_path):
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(tmp_path / "origin.git"), str(other))
    commit(other, "v2")
    git(other, "push", "-q", "origin", "main")

    assert problems(repo) == ["HEAD is 1 commit(s) behind origin/main: git pull --ff-only"]


def test_ahead_of_origin_main_is_refused(repo):
    commit(repo, "v2")

    assert problems(repo) == ["HEAD is 1 commit(s) ahead of origin/main: git push origin main"]


def test_diverged_from_origin_main_is_refused(repo, tmp_path):
    other = tmp_path / "other"
    git(tmp_path, "clone", "-q", str(tmp_path / "origin.git"), str(other))
    commit(other, "theirs")
    git(other, "push", "-q", "origin", "main")
    commit(repo, "ours")

    assert any("have diverged (1 ahead, 1 behind)" in p for p in problems(repo))


def test_a_detached_head_is_refused(repo):
    git(repo, "switch", "-q", "--detach", "HEAD")

    assert problems(repo) == ["HEAD is detached, not on main: git switch main"]


def test_another_branch_is_refused(repo):
    git(repo, "switch", "-q", "-c", "feature")

    assert problems(repo) == ["the checkout is on branch feature, not main: git switch main"]


@pytest.mark.parametrize("change", ["modified", "untracked"])
def test_a_dirty_tree_is_refused(repo, change):
    (repo / ("app.txt" if change == "modified" else "new.txt")).write_text("local\n")

    assert problems(repo) == [
        "the working tree has changes or untracked files: commit and push first"
    ]


def test_a_build_path_missing_from_head_is_refused(repo):
    assert problems(repo, context=("app.txt", "docker")) == [
        "not committed, but the images need them: docker"
    ]


# --- 4. gcloud's environment and the temporary env file -----------------------------------------


class FakeSubprocess:
    """Stands in for the subprocess module inside deploy.py: git answers a fixed commit, and each
    gcloud (or docker) call is recorded with its environment (and the env file's mode and contents
    while it exists). `described` holds the answers to `run services describe`, in order (None:
    not found); once they run out, the service is not found."""

    CalledProcessError = subprocess.CalledProcessError
    CompletedProcess = subprocess.CompletedProcess

    def __init__(self, *, deploy_fails: bool = False, describe_error: str | None = None):
        self.calls: list[tuple[list[str], dict | None]] = []
        self.env_files: list[tuple[Path, int, dict]] = []
        self.deploy_fails = deploy_fails
        self.describe_error = describe_error or "ERROR: Service [flow-web] could not be found."
        self.described: list[str | None] = []
        self.contexts: list[Path | None] = []  # the film each build context was made with

    def run(self, cmd, **kwargs):
        cmd = [str(part) for part in cmd]
        if cmd[0] == "git":
            return subprocess.CompletedProcess(cmd, 0, stdout="abc1234\n", stderr="")
        self.calls.append((cmd, kwargs.get("env")))
        done = subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        for arg in cmd:
            if arg.startswith("--env-vars-file="):
                path = Path(arg.split("=", 1)[1])
                mode = stat.S_IMODE(path.stat().st_mode)
                self.env_files.append((path, mode, json.loads(path.read_text())))
                if self.deploy_fails:
                    raise subprocess.CalledProcessError(1, cmd)
        if cmd[1:3] == ["projects", "describe"]:
            done.stdout = f"{PROJECT_NUMBER}\n"
        elif cmd[1:4] == ["run", "services", "describe"]:
            answer = self.described.pop(0) if self.described else None
            if answer is None:
                done.returncode, done.stderr = 1, self.describe_error
            else:
                done.stdout = answer
        return done

    def gcloud(self, *words: str) -> list[list[str]]:
        """The recorded gcloud calls that start with `words`."""
        n = len(words)
        calls = [cmd for cmd, _ in self.calls if cmd[0] == "gcloud"]
        return [cmd for cmd in calls if tuple(cmd[1 : n + 1]) == words]


@pytest.fixture
def fake(monkeypatch, tmp_path) -> FakeSubprocess:
    """gcloud and docker faked; no film unless a test gives one (the real ../presentation is never
    built here)."""
    fake = FakeSubprocess()
    monkeypatch.setattr(d, "subprocess", fake)

    @contextmanager
    def context(film=None):
        fake.contexts.append(film)
        yield tmp_path

    monkeypatch.setattr(d, "build_context", context)
    monkeypatch.setattr(d, "tree_problems", lambda **_: [])
    monkeypatch.setattr(d, "film_repo", lambda *_: None)
    return fake


@pytest.fixture
def film(monkeypatch, tmp_path) -> Path:
    """A film repository (../presentation) that builds: the fake build writes an index.html."""
    repo = tmp_path / "presentation"
    repo.mkdir()

    def build_film(source: Path, out: Path) -> str:
        assert source == repo
        out.mkdir(parents=True)
        (out / "index.html").write_text("<!doctype html>")
        return "ad-lock-2026-12-11-flow"

    monkeypatch.setattr(d, "film_repo", lambda *_: repo)
    monkeypatch.setattr(d, "build_film", build_film)
    return repo


def web_service(*urls: str) -> str:
    """The web service as `run services describe --format=json` shows it."""
    annotations = {"run.googleapis.com/urls": json.dumps(list(urls))}
    return json.dumps({"metadata": {"annotations": annotations}, "status": {"url": urls[0]}})


def test_every_gcloud_call_runs_with_its_logging_off(fake):
    deploy = d.Deploy(GOOD, dry_run=False)
    deploy.api()
    deploy.web(force_cors=True)  # every step, the API's CORS update included

    assert fake.gcloud("run", "services", "update")
    assert len(fake.calls) >= 6
    for cmd, env in fake.calls:
        assert cmd[0] == "gcloud"
        assert env is not None
        assert env["CLOUDSDK_CORE_DISABLE_FILE_LOGGING"] == "1"
        assert env["CLOUDSDK_CORE_VERBOSITY"] == "warning"
        assert env["CLOUDSDK_CORE_LOG_HTTP"] == "false"
        assert env.get("PATH") == os.environ.get("PATH")  # a copy of this environment
        assert no_sentinel(*cmd)


def test_the_env_file_is_private_holds_only_settings_and_is_removed(fake):
    d.Deploy(GOOD, dry_run=False).api()

    [(path, mode, env)] = fake.env_files
    assert mode == 0o600
    expected = {k: v for k, v in GOOD.items() if k not in (*d.DEPLOY_NAMES, "RUN_SERVICE_ACCOUNT")}
    assert env == {**expected, "CORS_ORIGINS": f"https://shop.example.invalid,{WEB_URL}"}
    assert not path.exists()


def test_the_env_file_is_removed_when_the_deploy_fails(fake, f44, tmp_path, capsys):
    fake.deploy_fails = True

    assert d.main(["api", "--env-file", str(write_env(tmp_path, GOOD))]) == 1

    [(env_path, _, _)] = fake.env_files
    assert not env_path.exists()
    out, err = capsys.readouterr()
    assert "deploy: gcloud run deploy failed (exit status 1)" in err
    assert "--env-vars-file" not in out + err  # never the command line
    assert no_sentinel(out, err)


def test_a_failed_lookup_stops_with_gclouds_message(fake, f44, tmp_path, capsys):
    fake.describe_error = "ERROR: (gcloud.run.services.describe) PERMISSION_DENIED"

    assert d.main(["api", "--env-file", str(write_env(tmp_path, GOOD))]) == 1
    err = capsys.readouterr().err
    assert "PERMISSION_DENIED" in err
    assert not any(cmd[1:3] == ["run", "deploy"] for cmd, _ in fake.calls)


# --- 5. A blocked deploy, and a dry run, run no gcloud ------------------------------------------


def test_a_blocked_deploy_runs_no_gcloud(fake, f44, tmp_path, capsys):
    values = {k: v for k, v in GOOD.items() if k != "OPENROUTER_API_KEY"}

    assert d.main(["api", "--env-file", str(write_env(tmp_path, values))]) == 1
    assert fake.calls == []
    assert "not deploying" in capsys.readouterr().err


def test_a_dry_run_prints_the_commands_and_runs_no_gcloud(fake, f44, tmp_path, capsys):
    assert d.main(["api", "--dry-run", "--env-file", str(write_env(tmp_path, GOOD))]) == 0

    assert fake.calls == []
    out, err = capsys.readouterr()
    assert "--min-instances=0 --max-instances=1" in out
    assert "--timeout=600" in out
    assert "<private temporary file: CORS_ORIGINS," in out
    assert "--set-env-vars" not in out
    assert no_sentinel(out, err)


def test_a_signal_exits_through_the_cleanup():
    with pytest.raises(SystemExit) as raised:
        d._exit_on_signal(15, None)
    assert raised.value.code == 143


# --- 6. The film in the web image ----------------------------------------------------------------

NO_FILM = "No film: ../presentation not found; building Flow without it"


def substitutions(out: str) -> str:
    [line] = [line for line in out.splitlines() if "--substitutions=" in line]
    return line.split("--substitutions=", 1)[1].split()[0].strip("'")


def test_a_dry_run_web_with_the_film_sets_the_flag(fake, f44, film, tmp_path, capsys):
    assert d.main(["web", "--dry-run", "--env-file", str(write_env(tmp_path, GOOD))]) == 0

    assert fake.calls == []
    out, err = capsys.readouterr()
    assert substitutions(out).endswith(",_VITE_FILM=1")
    assert "VITE_FILM_HOST=flow" in out  # the film's build is named
    assert NO_FILM not in out + err
    assert no_sentinel(out, err)


def test_a_dry_run_web_without_the_film_says_so_and_builds_flow_alone(fake, f44, tmp_path, capsys):
    assert d.main(["web", "--dry-run", "--env-file", str(write_env(tmp_path, GOOD))]) == 0

    assert fake.calls == []
    out, err = capsys.readouterr()
    assert substitutions(out).endswith(",_VITE_FILM=")
    assert NO_FILM in err
    assert no_sentinel(out, err)


def test_a_web_deploy_uploads_the_film_with_flow(fake, film):
    d.Deploy(GOOD, dry_run=False).web()

    [context] = fake.contexts
    assert context is not None and context.name == "film"
    [submit] = fake.gcloud("builds", "submit")
    assert any(arg.endswith(",_VITE_FILM=1") for arg in submit)
    assert not context.exists()  # the staging folder is gone after the upload


def test_an_api_build_never_carries_the_film(fake, film):
    d.Deploy(GOOD, dry_run=False).api()

    assert fake.contexts == [None]
    [submit] = fake.gcloud("builds", "submit")
    assert any(arg.endswith(",_VITE_FILM=") for arg in submit)


def test_a_failed_film_build_stops_the_deploy(fake, f44, film, monkeypatch, tmp_path, capsys):
    def broken(source: Path, out: Path) -> str:
        raise d.FilmBuildError("vite build failed (exit status 1)")

    monkeypatch.setattr(d, "build_film", broken)

    assert d.main(["web", "--env-file", str(write_env(tmp_path, GOOD))]) == 1
    assert "the film: vite build failed (exit status 1)" in capsys.readouterr().err
    assert not fake.gcloud("builds", "submit")
    assert not fake.gcloud("run", "deploy")


def test_the_build_context_holds_the_film(repo, tmp_path):
    film = tmp_path / "film-build"
    (film / "assets").mkdir(parents=True)
    (film / "index.html").write_text("<!doctype html>")
    (film / "assets" / "a.js").write_text("const a=1")

    with d.build_context(film, root=repo, context=("app.txt",)) as ctx:
        assert (ctx / "app.txt").read_text() == "v1"
        assert (ctx / "film" / "index.html").read_text() == "<!doctype html>"
        assert (ctx / "film" / "assets" / "a.js").is_file()


def test_the_build_context_without_a_film_has_an_empty_film_folder(repo):
    with d.build_context(None, root=repo, context=("app.txt",)) as ctx:
        assert (ctx / "film").is_dir()
        assert list((ctx / "film").iterdir()) == []


# --- 7. A web deploy leaves the API alone unless the web service's URLs changed -------------------

CORS_UNCHANGED = "CORS unchanged: the API is not touched (--cors forces the update)"
OTHER_URL = "https://flow-web-abc123-uc.a.run.app"


def test_web_leaves_the_api_alone_when_the_urls_are_the_same(fake, capsys):
    fake.described = [web_service(WEB_URL, OTHER_URL), web_service(WEB_URL, OTHER_URL)]

    d.Deploy(GOOD, dry_run=False).web()

    assert fake.gcloud("run", "deploy")
    assert fake.gcloud("run", "services", "update") == []
    out, err = capsys.readouterr()
    assert CORS_UNCHANGED in out
    assert no_sentinel(out, err)


def test_web_updates_the_api_when_the_urls_changed(fake, capsys):
    fake.described = [None, web_service(WEB_URL, OTHER_URL)]  # deployed for the first time

    d.Deploy(GOOD, dry_run=False).web()

    [update] = fake.gcloud("run", "services", "update")
    assert update[4] == "flow-api"
    origins = f"https://shop.example.invalid,{WEB_URL},{OTHER_URL}"  # the URLs sorted
    assert f"--update-env-vars=^@^CORS_ORIGINS={origins}" in update
    assert CORS_UNCHANGED not in capsys.readouterr().out


def test_web_with_cors_updates_the_api_anyway(fake, f44, tmp_path, capsys):
    fake.described = [web_service(WEB_URL), web_service(WEB_URL)]

    assert d.main(["web", "--cors", "--env-file", str(write_env(tmp_path, GOOD))]) == 0

    [update] = fake.gcloud("run", "services", "update")
    assert f"--update-env-vars=^@^CORS_ORIGINS=https://shop.example.invalid,{WEB_URL}" in update
    out, err = capsys.readouterr()
    assert CORS_UNCHANGED not in out
    assert no_sentinel(out, err)


def test_web_reads_the_urls_before_and_after_its_own_deploy(fake):
    d.Deploy(GOOD, dry_run=False).web()

    steps = [cmd[1:3] for cmd, _ in fake.calls if cmd[1:3] != ["projects", "describe"]]
    assert steps == [
        ["run", "services"],  # describe: the URLs before
        ["builds", "submit"],
        ["run", "deploy"],
        ["run", "services"],  # describe: the URLs after
    ]
    assert all(cmd[4] == "flow-web" for cmd in fake.gcloud("run", "services", "describe"))


def test_cors_is_only_for_web(fake, f44, tmp_path):
    with pytest.raises(SystemExit):
        d.main(["api", "--cors", "--env-file", str(write_env(tmp_path, GOOD))])
    assert fake.calls == []


# --- 8. local: the same image, built and run on this machine -------------------------------------

API_URL = f"https://flow-api-{PROJECT_NUMBER}.us-central1.run.app"


def test_a_dry_run_local_prints_the_docker_commands(fake, f44, film, tmp_path, capsys):
    assert d.main(["local", "--dry-run", "--env-file", str(write_env(tmp_path, GOOD))]) == 0

    assert fake.calls == []
    out, err = capsys.readouterr()
    [build] = [line.strip() for line in out.splitlines() if line.strip().startswith("docker build")]
    assert "-t flow-web:local" in build
    assert "VITE_API_URL=https://flow-api-" in build  # quoted: the number is a placeholder
    assert "--build-arg VITE_FILM=1" in build
    assert "docker run --rm -p 127.0.0.1:8088:8080 flow-web:local" in out  # this machine only
    assert "gcloud projects describe" in out  # the API's URL needs the project number, only that
    assert "gcloud run" not in out and "gcloud builds" not in out
    assert no_sentinel(out, err)


def test_a_dry_run_local_without_the_film_says_so(fake, f44, tmp_path, capsys):
    assert d.main(["local", "--dry-run", "--env-file", str(write_env(tmp_path, GOOD))]) == 0

    out, err = capsys.readouterr()
    [build] = [line.strip() for line in out.splitlines() if line.strip().startswith("docker build")]
    assert "--build-arg VITE_FILM=" in build and "VITE_FILM=1" not in build
    assert NO_FILM in err
    assert "?film" not in out  # no film link without the film


def test_local_builds_the_film_into_the_image_and_runs_it(fake, film, tmp_path, capsys):
    d.Deploy(GOOD, dry_run=False).local()

    gcloud = [cmd for cmd, _ in fake.calls if cmd[0] == "gcloud"]
    assert [cmd[1:3] for cmd in gcloud] == [["projects", "describe"]]
    docker = [cmd for cmd, _ in fake.calls if cmd[0] == "docker"]
    assert [cmd[1] for cmd in docker] == ["build", "run"]
    build, run = docker
    assert build[2:4] == ["-t", "flow-web:local"]
    assert f"--file={tmp_path / 'docker' / 'web.Dockerfile'}" in build
    assert f"VITE_API_URL={API_URL}" in build
    assert "VITE_FILM=1" in build
    assert build[-1] == str(tmp_path)
    assert run == ["docker", "run", "--rm", "-p", "127.0.0.1:8088:8080", "flow-web:local"]
    [context] = fake.contexts
    assert context is not None and context.name == "film"
    out, err = capsys.readouterr()
    assert "http://localhost:8088/?film" in out
    assert no_sentinel(out, err)

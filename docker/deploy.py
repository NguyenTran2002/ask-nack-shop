"""Build Flow's two images with Cloud Build and deploy them to Cloud Run (ARCHITECTURE.md
Section 8). The lead's checklist, in order, is docs/deploy.md.

    uv run python docker/deploy.py check   # make deploy-check: deploy.env, names only, never values
    uv run python docker/deploy.py api     # make deploy-api: the API, first
    uv run python docker/deploy.py web     # make deploy-web: the web UI, with the film
    uv run python docker/deploy.py local   # make web-local: the web image, built and run here

`--env-file PATH` reads PATH instead of deploy.env. `--dry-run` (api, web, local) prints the
commands instead of running them, and runs no gcloud, docker or film build at all: what it would
look up (the project number, the web service's URLs) shows as a placeholder.

The web image carries the film at /film/ (docker/film.py, imported from this script's folder,
which Python puts first on sys.path). `web` and `local` build it from ../presentation (or
FLOW_FILM_REPO) into a temporary folder and add it to the build as `film/`, with `VITE_FILM=1`;
without that repository they say so and build Flow without it. `web` then updates the API's
`CORS_ORIGINS` only if the web service's URLs changed during its deploy (`--cors` forces it), so a
web deploy otherwise leaves the API alone. `local` builds the same image with docker and runs it
at http://localhost:8088 until Ctrl-C; it needs gcloud only for the project number in the API's
URL.

deploy.env (git-ignored; template deploy.env.example) holds two kinds of names. The deploy's own
(`DEPLOY_NAMES`, `RUN_SERVICE_ACCOUNT`) stay in this script. Every other name must be a setting of
`nackshop.config.Settings`; those reach the API's Cloud Run service as environment variables,
through a private temporary file, and never an image, a build upload, git, a command line, this
script's output or gcloud's own logs (`QUIET_GCLOUD`). The check names lines and settings, never a
value or a line's content.

A deploy builds only a clean `main` that is exactly `origin/main` after a fetch, so the image tag
names the commit GitHub has. The build uploads `git archive HEAD` of the paths the Dockerfiles copy
(`CONTEXT`), so the image is that commit and nothing git-ignored can reach it.
"""

import argparse
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from io import BytesIO
from itertools import takewhile
from pathlib import Path
from urllib.parse import urlsplit

from dotenv.parser import parse_stream
from film import (
    FilmBuildError,
    build_film,
    film_repo,
    film_revision,
    vite_command,
    warn_unless_locked,
)
from pydantic import ValidationError
from pydantic_settings import SettingsError

from nackshop.config import Settings
from nackshop.partners.client import ShopifyCatalogClient

ROOT = Path(__file__).resolve().parents[1]
DEPLOY_ENV = ROOT / "deploy.env"

# gcloud logs every command's parsed arguments to its own log files, and `--env-vars-file` is
# parsed into the values themselves; debug verbosity would print them, and log_http would dump
# request bodies. Every gcloud call here turns all three off (the environment beats gcloud's own
# configuration).
QUIET_GCLOUD = {
    "CLOUDSDK_CORE_DISABLE_FILE_LOGGING": "1",
    "CLOUDSDK_CORE_VERBOSITY": "warning",
    "CLOUDSDK_CORE_LOG_HTTP": "false",
}

# The deploy's own names: where it deploys. Never sent to Cloud Run.
DEPLOY_NAMES = ("GCP_PROJECT", "GCP_REGION", "API_SERVICE", "WEB_SERVICE", "ARTIFACT_REPO")
# Optional: the services' runtime identity (blank: Cloud Run's default service account).
RUN_SERVICE_ACCOUNT = "RUN_SERVICE_ACCOUNT"
# The settings a deploy needs. RETRIEVER=atlas (F44): a missing secret or index stops the API
# instead of letting it answer from the fixture catalogs.
REQUIRED_SETTINGS = (
    "RETRIEVER",
    "MONGO_URI_PROJECT",
    "VOYAGE_API_KEY",
    "OPENROUTER_API_KEY",
    "STATE_SECRET",
)
# Settings with no use on Cloud Run, refused so their values never leave this machine.
NOT_ON_CLOUD_RUN = {
    "LI_API_KEY": "Local Intelligence is on the home LAN, out of Cloud Run's reach",
    "LI_BASE_URL": "Local Intelligence is on the home LAN, out of Cloud Run's reach",
    "LOCAL_MONGO_URI": "the local Atlas container is for development only",
}
# Settings deploy-check reads specially, so the overrides note doesn't list them.
EXPECTED_SETTINGS = {
    *REQUIRED_SETTINGS,
    "MONGO_URI_EXTENDED",
    "PARTNER_PROFILE_URL",
    "CORS_ORIGINS",
}
# The shape of a name the check may repeat back. Anything else on a line is never shown: it may
# be a pasted value.
NAME = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)*")
PLACEHOLDER = re.compile(r"<.*>")
FORMATS = {
    "GCP_PROJECT": (r"[a-z][-a-z0-9]{4,28}[a-z0-9]", "a project ID (not its number or name)"),
    "GCP_REGION": (r"[a-z]+-[a-z]+[0-9]+", "a region such as us-central1"),
    "API_SERVICE": (r"[a-z]([-a-z0-9]*[a-z0-9])?", "lowercase letters, digits and hyphens"),
    "WEB_SERVICE": (r"[a-z]([-a-z0-9]*[a-z0-9])?", "lowercase letters, digits and hyphens"),
    "ARTIFACT_REPO": (r"[a-z]([-a-z0-9]*[a-z0-9])?", "lowercase letters, digits and hyphens"),
    RUN_SERVICE_ACCOUNT: (r"[^@\s]+@[^@\s]+\.iam\.gserviceaccount\.com", "a service account email"),
}
REGION = "us-central1"  # F10: Iowa, next to Atlas clusters A and B
MIN_STATE_SECRET_CHARS = 32

# What the build uploads: every path the two Dockerfiles copy (a path missing here fails the build).
CONTEXT = (
    "pyproject.toml",
    "uv.lock",
    "README.md",
    "src",
    "fixtures",
    "manifests/colors-project-2020.jsonl",
    "manifests/colors-extended-2023.jsonl",
    "web/package.json",
    "web/package-lock.json",
    "web/index.html",
    "web/tsconfig.json",
    "web/vite.config.ts",
    "web/public",
    "web/src",
    "reports/partners/agent-profile.draft.json",
    "docker",
)
DOCKERFILES = {"api": "docker/api.Dockerfile", "web": "docker/web.Dockerfile"}
CLOUDBUILD = "docker/cloudbuild.yaml"
NO_FILM = "No film: ../presentation not found; building Flow without it"
CORS_UNCHANGED = "CORS unchanged: the API is not touched (--cors forces the update)"
# `local`: the web image, built and run on this machine.
LOCAL_IMAGE = "flow-web:local"
LOCAL_PORT = 8088
LOCAL_URL = f"http://localhost:{LOCAL_PORT}/"
# Scale to zero, and one instance at most, so the in-memory rate limiter is exact (F33).
SCALING = ("--min-instances=0", "--max-instances=1")
RESOURCES = {
    # A turn streams for up to 240 s of agent time (turn_timeout_s), plus a forced final answer
    # and a repair round that may run past it; a partner press adds its search before the
    # follow-up. The API ends every turn itself: Cloud Run's 600 s is only a backstop.
    "api": ("--memory=1Gi", "--cpu=1", "--cpu-boost", "--timeout=600"),
    "web": ("--memory=256Mi", "--cpu=1"),
}


# --- deploy.env ---------------------------------------------------------------------------------


def settings_names() -> set[str]:
    """The environment names `nackshop.config.Settings` reads."""
    return {name.upper() for name in Settings.model_fields}


def read_env(path: Path) -> tuple[dict[str, str], list[str], list[str]]:
    """deploy.env's names with a value, the names it lists blank, and its lines that aren't
    NAME=value, by line number only. Values are taken as written (no ${VAR} expansion); a later
    line wins, as in python-dotenv."""
    raw: dict[str, str] = {}
    problems = []
    with path.open(encoding="utf-8") as stream:
        for binding in parse_stream(stream):
            # The binding's text starts with any blank lines before it: count from its own line.
            text = binding.original.string
            line = binding.original.line + text[: len(text) - len(text.lstrip())].count("\n")
            if binding.error:
                problems.append(f"line {line} isn't NAME=value (not shown)")
            elif binding.key is None:
                continue  # a blank line or a comment
            elif binding.value is None:
                problems.append(f"line {line} has no '=' (not shown: it may be a pasted value)")
            elif not NAME.fullmatch(binding.key):
                problems.append(f"line {line} isn't NAME=value (not shown)")
            else:
                raw[binding.key] = binding.value
    values = {name: value for name, value in raw.items() if value}
    return values, [name for name, value in raw.items() if not value], problems


def check_env(path: Path) -> tuple[dict[str, str], list[str], list[str]]:
    """deploy.env's values, what stops a deploy, and notes. Messages name lines and settings,
    never a value."""
    problems: list[str] = []
    notes: list[str] = []
    if not path.is_file():
        problems.append(f"{path} is missing: copy deploy.env.example to deploy.env and fill it in")
        return {}, problems, notes
    path = path.resolve()
    if path.is_relative_to(ROOT):
        rel = str(path.relative_to(ROOT))
        tracked = subprocess.run(
            ["git", "ls-files", "--error-unmatch", rel], cwd=ROOT, capture_output=True
        )
        if tracked.returncode == 0:
            problems.append(f"{rel} is tracked by git: remove it from the index (git rm --cached)")
        elif subprocess.run(["git", "check-ignore", "-q", rel], cwd=ROOT).returncode != 0:
            problems.append(f"{rel} is not git-ignored: add it to .gitignore")
    if path.stat().st_mode & 0o077:
        notes.append(f"{path.name} is readable by other users: chmod 600 {path.name}")

    values, blank, line_problems = read_env(path)
    problems.extend(line_problems)
    known = settings_names()
    if "RETRIEVER" not in known:
        problems.append(
            "this checkout has no RETRIEVER setting (F44 not applied yet): its API would answer "
            "from the fixture catalogs"
        )
    allowed = known | set(DEPLOY_NAMES) | {RUN_SERVICE_ACCOUNT, "RETRIEVER"}
    for name in sorted(set(values) | set(blank)):
        if name not in allowed:
            problems.append(f"{name} is neither a deploy name nor a setting (a typo?)")
        elif name in NOT_ON_CLOUD_RUN and name in values:
            problems.append(f"{name} is refused: {NOT_ON_CLOUD_RUN[name]}")
    for name in (*DEPLOY_NAMES, *REQUIRED_SETTINGS):
        if name not in values:
            problems.append(f"{name} has no value")
    for name, value in sorted(values.items()):
        if PLACEHOLDER.fullmatch(value.strip()):
            problems.append(f"{name} is still a placeholder")
        elif name in FORMATS and not re.fullmatch(FORMATS[name][0], value):
            problems.append(f"{name} doesn't look like {FORMATS[name][1]}")

    if values.get("API_SERVICE") and values.get("API_SERVICE") == values.get("WEB_SERVICE"):
        problems.append("API_SERVICE and WEB_SERVICE must be two different services")
    if values.get("RETRIEVER", "atlas") != "atlas":
        problems.append("RETRIEVER must be atlas on Cloud Run (F44)")
    for name in ("MONGO_URI_PROJECT", "MONGO_URI_EXTENDED"):
        if name in values and not PLACEHOLDER.fullmatch(values[name]):
            problems.extend(_mongo_problems(name, values[name]))
    secret = values.get("STATE_SECRET", "")
    if secret and len(secret) < MIN_STATE_SECRET_CHARS:
        problems.append(f"STATE_SECRET is shorter than {MIN_STATE_SECRET_CHARS} characters")
    if profile := values.get("PARTNER_PROFILE_URL"):
        try:  # the API's own check, so a URL that passes here is one the API accepts
            ShopifyCatalogClient(profile)
        except ValueError as error:  # its messages never repeat the URL
            problems.append(f"PARTNER_PROFILE_URL: {error}")
    if any(not _is_origin(origin) for origin in _split(values.get("CORS_ORIGINS", ""))):
        problems.append(
            "CORS_ORIGINS holds an entry that isn't an origin (scheme://host[:port], no path "
            "or trailing slash: the API compares origins exactly)"
        )
    problems.extend(settings_errors(values))

    if values.get("GCP_REGION", REGION) != REGION:
        notes.append(f"GCP_REGION is not {REGION}: F10 puts Cloud Run next to the Atlas clusters")
    if "MONGO_URI_EXTENDED" not in values:
        notes.append("MONGO_URI_EXTENDED is blank: the extended range stays out (F44)")
    if "PARTNER_PROFILE_URL" not in values:
        notes.append("PARTNER_PROFILE_URL is blank: partner search stays off")
    if RUN_SERVICE_ACCOUNT not in values:
        notes.append(f"{RUN_SERVICE_ACCOUNT} is blank: the services run as Cloud Run's default")
    overrides = sorted(set(values) & known - EXPECTED_SETTINGS - set(NOT_ON_CLOUD_RUN))
    if overrides:
        notes.append(f"overrides nackshop.config defaults: {', '.join(overrides)}")
    return values, problems, notes


def _mongo_problems(name: str, uri: str) -> list[str]:
    """A connection string's shape: an Atlas or MongoDB URI, not a local one. Never echoes it."""
    scheme, _, rest = uri.partition("://")
    if scheme not in ("mongodb+srv", "mongodb"):
        return [f"{name} must start with mongodb+srv:// (Atlas) or mongodb://"]
    hosts = rest.rpartition("@")[2].split("/", 1)[0].split("?", 1)[0]
    if re.search(r"(^|,)(localhost|127\.0\.0\.1|\[::1\])(:|,|$)", hosts):
        return [f"{name} points at this machine (the local Atlas), not a cluster"]
    return []


@contextmanager
def _environment(values: Mapping[str, str]) -> Iterator[None]:
    """os.environ holding exactly `values` for the settings' names, restored afterwards."""
    saved = dict(os.environ)
    try:
        for name in settings_names():
            os.environ.pop(name, None)
        os.environ.update(values)
        yield
    finally:
        os.environ.clear()
        os.environ.update(saved)


def settings_errors(values: Mapping[str, str]) -> list[str]:
    """What `Settings` itself refuses in these values, read as the API reads them: from the
    environment, without a .env file. Names and pydantic's messages only, never the input."""
    settings = {name: value for name, value in values.items() if name in settings_names()}
    with _environment(settings):
        try:
            Settings(_env_file=None)
        except ValidationError as error:
            return [
                f"{'.'.join(str(part) for part in e['loc']).upper()}: {e['msg']}"
                for e in error.errors(include_input=False, include_url=False)
            ]
        except SettingsError as error:  # a list or JSON setting that doesn't parse
            field = re.search(r'field "(\w+)"', str(error))
            name = field.group(1).upper() if field else "a setting"
            return [f'{name} doesn\'t parse (a list setting is JSON, such as ["a", "b"])']
    return []


def _is_origin(origin: str) -> bool:
    parts = urlsplit(origin)
    return (
        parts.scheme in ("https", "http")
        and bool(parts.netloc)
        and not (parts.path or parts.query or parts.fragment)
    )


def _split(origins: str) -> list[str]:
    return [origin.strip() for origin in origins.split(",") if origin.strip()]


# --- git ----------------------------------------------------------------------------------------


def git(*args: str, root: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=root, text=True, capture_output=True)


def tree_problems(*, fetch: bool, root: Path = ROOT, context: Sequence[str] = CONTEXT) -> list[str]:
    """Why HEAD can't be deployed. Only a clean `main` that is exactly `origin/main` deploys
    (fetched first; a dry run compares with the last fetch), and every build path must be in it."""
    problems = []
    if fetch and git("fetch", "--quiet", "origin", "main", root=root).returncode:
        problems.append("git fetch origin main failed, so HEAD can't be checked against GitHub")
    branch = git("symbolic-ref", "--quiet", "--short", "HEAD", root=root)
    if branch.returncode:
        problems.append("HEAD is detached, not on main: git switch main")
    elif branch.stdout.strip() != "main":
        name = branch.stdout.strip()
        problems.append(f"the checkout is on branch {name}, not main: git switch main")
    counts = git("rev-list", "--left-right", "--count", "HEAD...origin/main", root=root)
    since = "origin/main" if fetch else "origin/main (as last fetched)"
    if counts.returncode:
        problems.append("there is no origin/main to compare with: git fetch origin")
    else:
        ahead, behind = (int(n) for n in counts.stdout.split())
        if ahead and behind:
            problems.append(
                f"HEAD and {since} have diverged ({ahead} ahead, {behind} behind): reconcile "
                "them on main first"
            )
        elif behind:
            problems.append(f"HEAD is {behind} commit(s) behind {since}: git pull --ff-only")
        elif ahead:
            problems.append(f"HEAD is {ahead} commit(s) ahead of {since}: git push origin main")
    if git("status", "--porcelain", root=root).stdout.strip():
        problems.append("the working tree has changes or untracked files: commit and push first")
    missing = [p for p in context if git("cat-file", "-e", f"HEAD:{p}", root=root).returncode]
    if missing:
        problems.append(f"not committed, but the images need them: {', '.join(missing)}")
    return problems


@contextmanager
def build_context(
    film: Path | None = None, *, root: Path = ROOT, context: Sequence[str] = CONTEXT
) -> Iterator[Path]:
    """`git archive HEAD` of `context`, unpacked into a temporary directory, plus `film/`: the
    film's build, or an empty folder (the web image copies it either way)."""
    archive = subprocess.run(
        ["git", "archive", "--format=tar", "HEAD", "--", *context],
        cwd=root,
        check=True,
        capture_output=True,
    ).stdout
    with tempfile.TemporaryDirectory(prefix="flow-build-") as tmp:
        with tarfile.open(fileobj=BytesIO(archive)) as tar:
            tar.extractall(tmp, filter="data")
        if film is None:
            (Path(tmp) / "film").mkdir()
        else:
            shutil.copytree(film, Path(tmp) / "film")
        yield Path(tmp)


# --- gcloud -------------------------------------------------------------------------------------


def gcloud_env() -> dict[str, str]:
    """The environment of every gcloud call: this one, with gcloud's logging off."""
    return {**os.environ, **QUIET_GCLOUD}


class Deploy:
    """The gcloud steps, run or (dry run) printed. deploy.env's settings are passed only through
    `env_vars_file`; every printed line holds deploy names, image tags and URLs only."""

    def __init__(self, values: Mapping[str, str], *, dry_run: bool):
        self.values, self.dry_run = values, dry_run
        self.project = self.get("GCP_PROJECT")
        self.region = self.get("GCP_REGION")
        self.tag = git("rev-parse", "--short", "HEAD").stdout.strip()
        self._number: str | None = None
        account = values.get(RUN_SERVICE_ACCOUNT)
        self.identity = (f"--service-account={account}",) if account else ()

    def get(self, name: str) -> str:
        return self.values.get(name) or f"<{name}>"

    def settings(self) -> dict[str, str]:
        return {
            k: v for k, v in self.values.items() if k not in (*DEPLOY_NAMES, RUN_SERVICE_ACCOUNT)
        }

    def gcloud(self, *args: str, lookup: str | None = None) -> str:
        """Runs gcloud in the project, with its logging off. `lookup` names a value whose output
        is captured (a dry run shows `<lookup>`); a failed lookup raises with gcloud's message."""
        cmd = ["gcloud", *args, f"--project={self.project}"]
        if self.dry_run:
            print(f"  {shlex.join(cmd)}")
            return f"<{lookup}>" if lookup else ""
        if lookup is None:
            subprocess.run(cmd, cwd=ROOT, check=True, env=gcloud_env())
            return ""
        done = subprocess.run(cmd, cwd=ROOT, text=True, capture_output=True, env=gcloud_env())
        if done.returncode:
            raise subprocess.CalledProcessError(done.returncode, cmd, stderr=done.stderr)
        return done.stdout.strip()

    def image(self, target: str) -> str:
        repo = f"{self.region}-docker.pkg.dev/{self.project}/{self.get('ARTIFACT_REPO')}"
        return f"{repo}/{target}:{self.tag}"

    def deterministic_url(self, service: str) -> str:
        if self._number is None:
            fmt = "--format=value(projectNumber)"
            self._number = self.gcloud(
                "projects", "describe", self.project, fmt, lookup="PROJECT_NUMBER"
            )
        return f"https://{service}-{self._number}.{self.region}.run.app"

    def service_urls(self, service: str) -> list[str]:
        """Every URL Cloud Run serves `service` on (the deterministic one before it exists). Only
        the web service is described: its configuration holds no secrets."""
        fixed = self.deterministic_url(service)
        describe = ("run", "services", "describe", service, f"--region={self.region}")
        try:
            out = self.gcloud(*describe, "--format=json", lookup=f"{service} as JSON")
        except subprocess.CalledProcessError as error:
            if "could not be found" in (error.stderr or ""):
                return [fixed]  # not deployed yet
            raise
        if self.dry_run:
            return [fixed]
        doc = json.loads(out)
        annotations = doc.get("metadata", {}).get("annotations", {})
        urls = json.loads(annotations.get("run.googleapis.com/urls", "[]"))
        return sorted({*urls, doc.get("status", {}).get("url", fixed), fixed})

    def cors_origins(self) -> str:
        """deploy.env's CORS_ORIGINS plus every URL of the web service."""
        extra = _split(self.values.get("CORS_ORIGINS", ""))
        return ",".join(dict.fromkeys([*extra, *self.service_urls(self.get("WEB_SERVICE"))]))

    @contextmanager
    def film(self) -> Iterator[Path | None]:
        """The film built for Flow into a temporary folder, removed afterwards; None, said loudly,
        when its repository isn't there to build it (a dry run only names the build)."""
        repo = film_repo()
        if repo is None:
            sys.stdout.flush()
            print(NO_FILM, file=sys.stderr)
            print("  (it needs the repository, or FLOW_FILM_REPO, after npm ci)", file=sys.stderr)
            yield None
            return
        if self.dry_run:
            rev = film_revision(repo)
            sys.stdout.flush()
            warn_unless_locked(repo, rev)
            build = shlex.join(vite_command(Path("<temporary folder>")))
            print(f"  (cd {shlex.quote(str(repo))} && VITE_FILM_HOST=flow {build})  # at {rev}")
            yield Path("<the film's build>")
            return
        with tempfile.TemporaryDirectory(prefix="flow-film-") as tmp:
            out = Path(tmp) / "film"
            rev = build_film(repo, out)
            print(f"Film: {rev} from {repo}, built and checked; served at /film/")
            yield out

    def build(self, target: str, image: str, api_url: str = "", film: Path | None = None) -> None:
        subs = (
            f"_DOCKERFILE={DOCKERFILES[target]},_IMAGE={image},_VITE_API_URL={api_url},"
            f"_VITE_FILM={'' if film is None else '1'}"
        )
        if self.dry_run:
            ctx = "<git archive HEAD of the build paths>"
            self.gcloud(
                "builds", "submit", ctx, f"--config={ctx}/{CLOUDBUILD}", f"--substitutions={subs}"
            )
            return
        with build_context(film) as ctx:
            config = f"--config={ctx / CLOUDBUILD}"
            self.gcloud("builds", "submit", str(ctx), config, f"--substitutions={subs}")

    @contextmanager
    def env_vars_file(self, env: Mapping[str, str]) -> Iterator[str]:
        """The `--env-vars-file` argument: a private temporary file, deleted afterwards. It
        replaces every variable of the service, so none go stale."""
        if self.dry_run:
            yield f"--env-vars-file=<private temporary file: {', '.join(sorted(env))}>"
            return
        fd, path = tempfile.mkstemp(prefix="flow-env-", suffix=".yaml")  # mode 600
        try:
            with os.fdopen(fd, "w") as file:
                json.dump(dict(env), file)  # JSON is valid YAML
            yield f"--env-vars-file={path}"
        finally:
            os.unlink(path)

    def run_deploy(self, target: str, service: str, image: str, *extra: str) -> None:
        self.gcloud(
            "run", "deploy", service, f"--image={image}", f"--region={self.region}",
            "--allow-unauthenticated", *SCALING, *RESOURCES[target], *self.identity, *extra,
        )  # fmt: skip

    def api(self) -> None:
        image = self.image("api")
        self.build("api", image)
        env = {**self.settings(), "CORS_ORIGINS": self.cors_origins()}
        with self.env_vars_file(env) as env_arg:
            self.run_deploy("api", self.get("API_SERVICE"), image, env_arg)
        url = self.deterministic_url(self.get("API_SERVICE"))
        print(f"API: {url}  Check: curl -s {url}/api/health  Next: make deploy-web")

    def web(self, force_cors: bool = False) -> None:
        api_url = self.deterministic_url(self.get("API_SERVICE"))
        image = self.image("web")
        # The origins the API is given (deploy.env's, plus the web service's URLs), before and
        # after this deploy. Only the web service is described, never the API: its configuration
        # holds the secrets. A lookup that fails stops here, before the build.
        before = self.cors_origins()
        with self.film() as film:
            self.build("web", image, api_url, film)
        self.run_deploy("web", self.get("WEB_SERVICE"), image)
        after = self.cors_origins()
        # Updating the API makes a new API revision: only when its list would change.
        if force_cors or after != before:
            self.update_cors(after)
        elif self.dry_run:
            print("  # then, only if the web service's URLs changed (--cors forces it):")
            self.update_cors(after)
        else:
            print(CORS_UNCHANGED)
        web_url = self.deterministic_url(self.get("WEB_SERVICE"))
        print(f"Web: {web_url}  Scripted demo: {web_url}/?api=scripted  API: {api_url}")

    def update_cors(self, origins: str) -> None:
        """Lets the API accept `origins`. `^@^` makes `@` the list separator, since the value holds
        commas."""
        self.gcloud(
            "run", "services", "update", self.get("API_SERVICE"), f"--region={self.region}",
            f"--update-env-vars=^@^CORS_ORIGINS={origins}",
        )  # fmt: skip

    def local(self) -> None:
        """The image `web` would deploy, film included, built with docker from the same context and
        run here until Ctrl-C. Its page calls the live API."""
        api_url = self.deterministic_url(self.get("API_SERVICE"))
        with self.film() as film:
            with_film = film is not None
            args = (
                "--build-arg", f"VITE_API_URL={api_url}",
                "--build-arg", f"VITE_FILM={'1' if with_film else ''}",
            )  # fmt: skip
            dockerfile = DOCKERFILES["web"]
            if self.dry_run:
                ctx = "<git archive HEAD of the build paths>"
                self.docker("build", "-t", LOCAL_IMAGE, f"--file={ctx}/{dockerfile}", *args, ctx)
            else:
                with build_context(film) as ctx:
                    file = f"--file={ctx / dockerfile}"
                    self.docker("build", "-t", LOCAL_IMAGE, file, *args, str(ctx))
        film_link = f"  The film: {LOCAL_URL}?film" if with_film else ""
        print(f"Flow: {LOCAL_URL}{film_link}  Scripted demo: {LOCAL_URL}?api=scripted")
        print(f"  It calls {api_url}, which answers the origins in its CORS_ORIGINS only.")
        print("  Ctrl-C stops it.")
        # This machine only: published on the loopback address, not on every network it is on.
        run = ("run", "--rm", "-p", f"127.0.0.1:{LOCAL_PORT}:8080", LOCAL_IMAGE)
        try:
            self.docker(*run)
        except KeyboardInterrupt:
            # Ctrl-C reached docker too: it stops the container, and --rm removes it.
            print(f"\nStopped {LOCAL_IMAGE}.")

    def docker(self, *args: str) -> None:
        """Runs docker in the foreground (a dry run prints the command)."""
        cmd = ["docker", *args]
        if self.dry_run:
            print(f"  {shlex.join(cmd)}")
            return
        subprocess.run(cmd, cwd=ROOT, check=True)


# --- main ---------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("target", choices=("check", "api", "web", "local"))
    parser.add_argument("--env-file", type=Path, default=DEPLOY_ENV)
    parser.add_argument("--dry-run", action="store_true", help="print the commands, run none")
    parser.add_argument(
        "--cors", action="store_true", help="web: update the API's CORS_ORIGINS even if unchanged"
    )
    args = parser.parse_args(argv)
    if args.cors and args.target != "web":
        parser.error("--cors goes with web only")

    values, problems, notes = check_env(args.env_file)
    name = args.env_file.name
    print(f"{name}: {len(values)} names set: {', '.join(sorted(values)) or 'none'}")
    for note in notes:
        print(f"  note: {note}")
    if args.target in ("api", "web"):
        problems += tree_problems(fetch=not args.dry_run)
    elif args.target == "local":  # never published: the tree only makes notes
        for problem in tree_problems(fetch=False):
            print(f"  note: the image is HEAD as committed, and a deploy would refuse: {problem}")
    if problems:
        sys.stdout.flush()
        if args.target == "check":
            heading = f"{name} is not ready"
        elif args.target == "local":
            heading = "a real run would stop here" if args.dry_run else "not building"
        else:
            heading = "a real deploy would stop here" if args.dry_run else "not deploying"
        print(f"{heading} ({len(problems)} problems):", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        if not args.dry_run:
            return 1
    elif args.target == "check":
        print(f"{name} is ready.")
    if args.target == "check":
        return 1 if problems else 0

    deploy = Deploy(values, dry_run=args.dry_run)
    if args.dry_run:
        print(f"Dry run: the commands `deploy.py {args.target}` would run, in order:")
    try:
        if args.target == "api":
            deploy.api()
        elif args.target == "web":
            deploy.web(force_cors=args.cors)
        else:
            deploy.local()
    except subprocess.CalledProcessError as error:
        # Never the whole command line: its tool's own message is above, or (a lookup's) here.
        words = takewhile(lambda part: not part.startswith("-"), map(str, error.cmd[:3]))
        print(f"deploy: {' '.join(words)} failed (exit status {error.returncode})", file=sys.stderr)
        if error.stderr:
            print(error.stderr.rstrip(), file=sys.stderr)
        return 1
    except FilmBuildError as error:
        print(f"deploy: the film: {error}", file=sys.stderr)
        return 1
    return 1 if problems else 0


def _exit_on_signal(signum: int, frame: object) -> None:
    """A closed terminal or a kill still runs the `finally` blocks that delete temporary files."""
    sys.exit(128 + signum)


if __name__ == "__main__":
    for sig in (signal.SIGTERM, getattr(signal, "SIGHUP", None)):
        if sig is not None:
            signal.signal(sig, _exit_on_signal)
    sys.exit(main())

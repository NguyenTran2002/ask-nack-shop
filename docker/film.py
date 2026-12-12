"""The film ("A minute with Flow") for flow-web's image, served at /film/ (docker/deploy.py).

The film is a separate project, kept out of this repository: its source is the private repository
beside it (`../presentation`, or `FLOW_FILM_REPO`). The deploy builds it from there, read only:
Vite runs in that repository with its config loaded by Node itself (`--configLoader native`) and
writes only to the output folder given, outside both repositories. `VITE_FILM_HOST=flow` selects
the film's embedding mode for Flow; `--base ./` makes every URL relative, so the same build works
at `/film/` on the run.app address and under the gateway's prefix.

The build is checked before it is used: its page and music are there, no path in its code or styles
starts at the site's root, and no path has a segment `ad` (ad blockers hide such addresses). It
records the tag it came from in `BUILT-FROM.txt`. A tag other than the lock is built anyway (the
film repository's call) but named loudly.
"""

import os
import re
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILM_LOCK_TAG = "ad-lock-2026-12-11-flow"
REQUIRED = ("index.html", "audio/track-1-sunday-morning-lullaby.mp3")

# The film's public folders, which its code names by path.
PUBLIC_DIRS = ("audio", "paper", "img", "fonts")
_DIRS = "|".join(PUBLIC_DIRS)
# A quote (any of the three) followed by a root-absolute path into one of the public folders.
_LITERAL = re.compile(r"""(["'`])/(""" + _DIRS + r""")/""")
_CSS_URL = re.compile(r"""url\(\s*["']?/(""" + _DIRS + r""")/""")
# A path the code builds from the root: `img.src = \`/${photo}\`` (minified: src=`/${t}`).
_FROM_ROOT = re.compile(r"`/\$\{")
TEXT_SUFFIXES = (".js", ".css", ".html")


class FilmBuildError(RuntimeError):
    """The film couldn't be built, or its build fails the check."""


def film_repo(env: Mapping[str, str] = os.environ) -> Path | None:
    """The film's repository (`FLOW_FILM_REPO`, else `presentation` beside this repository), or
    None unless it can be built there (its `node_modules/.bin/vite`, from `npm ci`)."""
    configured = env.get("FLOW_FILM_REPO")
    repo = Path(configured).expanduser() if configured else ROOT.parent / "presentation"
    return repo if (repo / "node_modules" / ".bin" / "vite").is_file() else None


def vite_command(out: Path) -> list[str]:
    """The build, run in the film's repository (with `VITE_FILM_HOST=flow`)."""
    return [
        "./node_modules/.bin/vite", "build", "--configLoader", "native", "--base", "./",
        "--outDir", str(out), "--emptyOutDir", "--logLevel", "warn",
    ]  # fmt: skip


def film_revision(repo: Path) -> str:
    """`git describe --tags --always --dirty` of the film's repository ("unknown" if it fails)."""
    done = subprocess.run(
        ["git", "describe", "--tags", "--always", "--dirty"],
        cwd=repo,
        text=True,
        capture_output=True,
    )
    return (done.stdout.strip() if done.returncode == 0 else "") or "unknown"


def warn_unless_locked(repo: Path, rev: str) -> None:
    if rev != FILM_LOCK_TAG:
        print(
            f"WARNING: the film ({repo}) is at {rev}, not at its lock tag {FILM_LOCK_TAG}; "
            "building it anyway",
            file=sys.stderr,
        )


def build_film(repo: Path, out: Path) -> str:
    """Builds the film for Flow from `repo` into `out` (emptied first), checks it, records its tag
    in `out/BUILT-FROM.txt`, and returns that tag."""
    repo, out = Path(repo).resolve(), Path(out).resolve()
    rev = film_revision(repo)
    warn_unless_locked(repo, rev)
    sys.stdout.flush()
    done = subprocess.run(vite_command(out), cwd=repo, env={**os.environ, "VITE_FILM_HOST": "flow"})
    if done.returncode:
        raise FilmBuildError(f"vite build failed (exit status {done.returncode}) in {repo}")
    check_film(out)
    (out / "BUILT-FROM.txt").write_text(f"{rev}\n", encoding="utf-8")
    return rev


def check_film(out: Path) -> None:
    """Raises, listing every problem, unless the build at `out` has its page and music, keeps every
    path into its public folders relative, and has no path segment `ad`."""
    problems = [f"{name} is missing" for name in REQUIRED if not (out / name).is_file()]
    for path in sorted(out.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(out)
        if "ad" in rel.parts:
            problems.append(f"{rel.as_posix()}: a path segment is `ad` (ad blockers hide it)")
        if path.suffix not in TEXT_SUFFIXES:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in _LITERAL.finditer(text):
            problems.append(f"{rel.as_posix()}: root-absolute path {m.group(0)[1:]}...")
        for m in _CSS_URL.finditer(text):
            problems.append(f"{rel.as_posix()}: root-absolute url({m.group(0)[4:].lstrip()}...)")
        for _ in _FROM_ROOT.finditer(text):
            problems.append(f"{rel.as_posix()}: a path built from the root (`/${{...}}`)")
    if problems:
        lines = "\n".join(f"  - {problem}" for problem in problems)
        raise FilmBuildError(f"the film's build at {out} fails its check:\n{lines}")

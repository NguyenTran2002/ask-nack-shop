"""Tests for docker/film.py, the film's build for flow-web (served at /film/).

- check_film passes a build whose paths are all relative, and refuses one with a missing file, a
  root-absolute path into the film's public folders (quoted, in url(), or built in code), or a
  path segment `ad`.
- film_repo finds the film's repository only where it can be built.
- build_film runs Vite in the film's repository in Flow's mode, names a tag other than the lock
  loudly, checks the build and records the tag.

No network: Vite is a fake script, and git runs on local repositories in tmp_path.
"""

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

FILM = Path(__file__).resolve().parents[3] / "docker" / "film.py"


def _load():
    spec = importlib.util.spec_from_file_location("film", FILM)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


f = _load()

MP3 = "audio/track-1-sunday-morning-lullaby.mp3"


def good_tree(out: Path) -> Path:
    """The smallest build that passes: every path relative."""
    (out / "assets").mkdir(parents=True)
    (out / "audio").mkdir()
    (out / "index.html").write_text('<script type="module" src="./assets/a.js"></script>\n')
    (out / MP3).write_bytes(b"ID3")
    (out / "assets" / "a.js").write_text(
        "const track=`./audio/track-1-sunday-morning-lullaby.mp3`;e.src=`./${t}`;\n"
    )
    (out / "assets" / "a.css").write_text("@font-face{src:url(../fonts/x.woff2)}\n")
    return out


# --- check_film --------------------------------------------------------------------------------


def test_a_build_with_relative_paths_passes(tmp_path):
    f.check_film(good_tree(tmp_path))


@pytest.mark.parametrize(
    ("name", "text", "expected"),
    [
        ("assets/a.js", 'fetch("/audio/x.mp3")', "assets/a.js: root-absolute path /audio/"),
        ("assets/b.js", "od(`/paper/grain.svg`)", "assets/b.js: root-absolute path /paper/"),
        ("assets/a.css", "src:url(/fonts/x.woff2)", "assets/a.css: root-absolute url(/fonts/"),
        ("index.html", "<img src='/img/a.jpg'>", "index.html: root-absolute path /img/"),
        ("assets/c.js", "e.src=`/${t}`", "assets/c.js: a path built from the root"),
        ("assets/d.js", "const u=`/${dir}/x.svg`", "assets/d.js: a path built from the root"),
    ],
)
def test_a_root_absolute_path_is_refused(tmp_path, name, text, expected):
    good_tree(tmp_path)
    (tmp_path / name).write_text(text)

    with pytest.raises(f.FilmBuildError) as raised:
        f.check_film(tmp_path)
    assert expected in str(raised.value)


@pytest.mark.parametrize("missing", ["index.html", MP3])
def test_a_missing_file_is_refused(tmp_path, missing):
    good_tree(tmp_path)
    (tmp_path / missing).unlink()

    with pytest.raises(f.FilmBuildError) as raised:
        f.check_film(tmp_path)
    assert f"{missing} is missing" in str(raised.value)


def test_a_path_segment_ad_is_refused(tmp_path):
    good_tree(tmp_path)
    (tmp_path / "ad").mkdir()
    (tmp_path / "ad" / "note.txt").write_text("x")

    with pytest.raises(f.FilmBuildError) as raised:
        f.check_film(tmp_path)
    assert "ad/note.txt: a path segment is `ad`" in str(raised.value)


def test_every_problem_is_listed(tmp_path):
    good_tree(tmp_path)
    (tmp_path / MP3).unlink()
    (tmp_path / "assets" / "a.js").write_text('fetch("/audio/x.mp3");e.src=`/${t}`')

    with pytest.raises(f.FilmBuildError) as raised:
        f.check_film(tmp_path)
    message = str(raised.value)
    assert f"{MP3} is missing" in message
    assert "root-absolute path /audio/" in message
    assert "a path built from the root" in message


# --- film_repo ---------------------------------------------------------------------------------


def with_vite(repo: Path, script: str = "#!/bin/sh\nexit 0\n") -> Path:
    vite = repo / "node_modules" / ".bin" / "vite"
    vite.parent.mkdir(parents=True)
    vite.write_text(script)
    vite.chmod(0o755)
    return repo


def test_film_repo_is_none_without_vite(tmp_path):
    (tmp_path / "film").mkdir()

    assert f.film_repo({"FLOW_FILM_REPO": str(tmp_path / "film")}) is None
    assert f.film_repo({"FLOW_FILM_REPO": str(tmp_path / "nowhere")}) is None


def test_film_repo_honours_flow_film_repo(tmp_path):
    repo = with_vite(tmp_path / "film")

    assert f.film_repo({"FLOW_FILM_REPO": str(repo)}) == repo


def test_film_repo_defaults_to_presentation_beside_the_repo(monkeypatch, tmp_path):
    monkeypatch.setattr(f, "ROOT", tmp_path / "ask-nack-shop")
    assert f.film_repo({}) is None

    repo = with_vite(tmp_path / "presentation")
    assert f.film_repo({}) == repo


# --- build_film --------------------------------------------------------------------------------

GIT_ENV = {
    **os.environ,
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "Test",
    "GIT_AUTHOR_EMAIL": "test@example.invalid",
    "GIT_COMMITTER_NAME": "Test",
    "GIT_COMMITTER_EMAIL": "test@example.invalid",
}

# A stand-in for Vite: writes a build into --outDir, recording its arguments, its working folder
# and VITE_FILM_HOST, so the test can see how it was called. FAKE_VITE_JS replaces the bundle.
FAKE_VITE = r"""#!/bin/sh
while [ $# -gt 0 ]; do
  if [ "$1" = "--outDir" ]; then out=$2; fi
  shift
done
mkdir -p "$out/assets" "$out/audio"
printf '%s\n' "$PWD" "$VITE_FILM_HOST" > "$out/called.txt"
printf '<script src="./assets/a.js"></script>' > "$out/index.html"
printf 'ID3' > "$out/audio/track-1-sunday-morning-lullaby.mp3"
printf '%s' "${FAKE_VITE_JS:-const a=1}" > "$out/assets/a.js"
exit "${FAKE_VITE_EXIT:-0}"
"""


def film_git_repo(tmp_path: Path, tag: str | None) -> Path:
    repo = with_vite(tmp_path / "presentation", FAKE_VITE)
    (repo / ".gitignore").write_text("node_modules/\n")
    (repo / "main.ts").write_text("export {}\n")
    for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-q", "-m", "film")):
        subprocess.run(["git", *args], cwd=repo, env=GIT_ENV, check=True, capture_output=True)
    if tag:
        subprocess.run(["git", "tag", tag], cwd=repo, env=GIT_ENV, check=True)
    return repo


def test_build_film_builds_in_flows_mode_and_records_the_tag(tmp_path, capsys):
    repo = film_git_repo(tmp_path, f.FILM_LOCK_TAG)
    out = tmp_path / "staging" / "film"

    assert f.build_film(repo, out) == f.FILM_LOCK_TAG

    where, host = (out / "called.txt").read_text().split()
    assert Path(where).resolve() == repo.resolve()
    assert host == "flow"
    assert (out / "BUILT-FROM.txt").read_text() == f"{f.FILM_LOCK_TAG}\n"
    assert "WARNING" not in capsys.readouterr().err


def test_build_film_names_another_tag_loudly_and_builds_anyway(tmp_path, capsys):
    repo = film_git_repo(tmp_path, "ad-lock-2026-12-10d")
    out = tmp_path / "staging" / "film"

    assert f.build_film(repo, out) == "ad-lock-2026-12-10d"

    err = capsys.readouterr().err
    assert "WARNING" in err
    assert f"at ad-lock-2026-12-10d, not at its lock tag {f.FILM_LOCK_TAG}" in err
    assert (out / "BUILT-FROM.txt").read_text() == "ad-lock-2026-12-10d\n"


def test_build_film_stops_when_vite_fails(monkeypatch, tmp_path):
    repo = film_git_repo(tmp_path, f.FILM_LOCK_TAG)
    monkeypatch.setenv("FAKE_VITE_EXIT", "3")

    with pytest.raises(f.FilmBuildError) as raised:
        f.build_film(repo, tmp_path / "staging" / "film")
    assert "vite build failed (exit status 3)" in str(raised.value)


def test_build_film_stops_when_the_check_fails(monkeypatch, tmp_path):
    repo = film_git_repo(tmp_path, f.FILM_LOCK_TAG)
    out = tmp_path / "staging" / "film"
    monkeypatch.setenv("FAKE_VITE_JS", 'fetch("/audio/x.mp3")')

    with pytest.raises(f.FilmBuildError) as raised:
        f.build_film(repo, out)
    assert "root-absolute path /audio/" in str(raised.value)
    assert not (out / "BUILT-FROM.txt").exists()

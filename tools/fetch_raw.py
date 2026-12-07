# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Fetch a raw source file into data/raw/ and check its sha256. Standard library only.

Usage (from the repo root; `make raw-2020`, `make raw-2023`):

    uv run tools/fetch_raw.py raw-2020   # the pinned 2020 Parquet file (ARCHITECTURE.md 4.1)
    uv run tools/fetch_raw.py raw-2023   # the 2023 raw records, a private release asset (4.2)

A file already present with the right checksum is left alone; one with the wrong checksum is
fetched again. A fetched file whose checksum doesn't match is deleted and the command fails. The
2023 file comes through the GitHub CLI (`gh`, logged in with access to the repo); its checksum is
`outputs.raw_records.sha256` in manifests/extended-2023-summary.json (of the .gz file itself).
"""

import argparse
import hashlib
import json
import subprocess
import sys
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

URL_2020 = (
    "https://huggingface.co/datasets/calmgoose/amazon-product-data-2020/resolve/"
    "62cbb18b25402f16f351ceae796f71d0010134db/default/train/0000.parquet"
)
SHA256_2020 = "e35c8d88821860cbd3ddd8108f5f626265f68f475c56134df28f1767c62e4567"
DEST_2020 = REPO / "data" / "raw" / "2020" / "0000.parquet"

RELEASE_2023 = "data-2023-v1"
ASSET_2023 = "extended-2023-raw.jsonl.gz"
DIR_2023 = REPO / "data" / "raw" / "2023"
SUMMARY_2023 = REPO / "manifests" / "extended-2023-summary.json"

CHUNK = 1 << 20


class FetchError(Exception):
    pass


def shown(path: Path) -> Path:
    """`path` relative to the repo when it's inside it, for messages and gh's --dir."""
    return path.relative_to(REPO) if path.is_relative_to(REPO) else path


def saved(path: Path) -> None:
    print(f"Saved {shown(path)} ({path.stat().st_size:,} bytes, sha256 verified)")


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(CHUNK):
            h.update(chunk)
    return h.hexdigest()


def already_valid(path: Path, sha256: str) -> bool:
    """True if `path` holds the expected file. A file with the wrong checksum is deleted."""
    if not path.exists():
        return False
    if sha256_of(path) == sha256:
        print(f"{shown(path)}: present, sha256 verified")
        return True
    print(f"{shown(path)}: wrong sha256, fetching it again")
    path.unlink()
    return False


def verify(path: Path, sha256: str) -> None:
    """Keep `path` only if its checksum matches; otherwise delete it and fail."""
    actual = sha256_of(path)
    if actual != sha256:
        path.unlink()
        raise FetchError(f"{path.name}: sha256 {actual} is not the pinned {sha256}; deleted")


def download(url: str, dest: Path, sha256: str) -> None:
    if already_valid(dest, sha256):
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    print(f"Downloading {url}")
    try:
        with urllib.request.urlopen(url, timeout=60) as resp, part.open("wb") as out:
            while chunk := resp.read(CHUNK):
                out.write(chunk)
    except OSError as e:
        part.unlink(missing_ok=True)
        raise FetchError(f"download failed: {e}") from e
    verify(part, sha256)
    part.replace(dest)
    saved(dest)


def pinned_sha256_2023(summary: Path) -> str:
    if not summary.exists():
        raise FetchError(
            f"{summary.name} is missing: the 2023 selection hasn't landed on main yet. "
            "Pull main, or ask the lead."
        )
    try:
        sha256 = json.loads(summary.read_text())["outputs"]["raw_records"]["sha256"]
    except (ValueError, KeyError, TypeError):
        sha256 = None
    if not isinstance(sha256, str) or len(sha256) != 64:
        raise FetchError(f"{summary.name} has no valid outputs.raw_records.sha256")
    return sha256


def fetch_2023(summary: Path = SUMMARY_2023, dest_dir: Path = DIR_2023) -> None:
    sha256 = pinned_sha256_2023(summary)
    dest = dest_dir / ASSET_2023
    if already_valid(dest, sha256):
        return
    dest_dir.mkdir(parents=True, exist_ok=True)
    cmd = ["gh", "release", "download", RELEASE_2023, "--pattern", ASSET_2023]
    cmd += ["--dir", str(shown(dest_dir))]
    try:
        result = subprocess.run(cmd, cwd=REPO)
    except FileNotFoundError as e:
        raise FetchError("needs the GitHub CLI (cli.github.com), then gh auth login") from e
    if result.returncode != 0 or not dest.exists():
        dest.unlink(missing_ok=True)
        raise FetchError(
            f"gh could not download {ASSET_2023} from release {RELEASE_2023}: the release may "
            "not exist yet, or your gh login has no access to the repo (gh auth status)"
        )
    verify(dest, sha256)
    saved(dest)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    p.add_argument("source", choices=["raw-2020", "raw-2023"])
    args = p.parse_args()
    try:
        if args.source == "raw-2020":
            download(URL_2020, DEST_2020, SHA256_2020)
        else:
            fetch_2023()
    except FetchError as e:
        sys.exit(f"fetch_raw: {e}")


if __name__ == "__main__":
    main()

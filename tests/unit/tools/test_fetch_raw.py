"""Tests for tools/fetch_raw.py: checksums decide what is kept (file:// URLs and a fake gh, no
network; the script is loaded from its path)."""

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "tools" / "fetch_raw.py"


def _load():
    spec = importlib.util.spec_from_file_location("fetch_raw", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


m = _load()

DATA = b"pinned bytes"
SHA = hashlib.sha256(DATA).hexdigest()
SUMMARY = {"outputs": {"raw_records": {"path": "data/raw/2023/x.jsonl.gz", "sha256": SHA}}}


@pytest.fixture
def source(tmp_path) -> str:
    src = tmp_path / "source.parquet"
    src.write_bytes(DATA)
    return src.as_uri()


def test_download_saves_a_verified_file(tmp_path, source):
    dest = tmp_path / "raw" / "0000.parquet"
    m.download(source, dest, SHA)
    assert dest.read_bytes() == DATA
    assert not dest.with_name("0000.parquet.part").exists()


def test_download_with_wrong_checksum_deletes_and_fails(tmp_path, source):
    dest = tmp_path / "raw" / "0000.parquet"
    with pytest.raises(m.FetchError, match="sha256"):
        m.download(source, dest, "0" * 64)
    assert list(dest.parent.iterdir()) == []


def test_valid_file_is_kept_without_fetching(tmp_path):
    dest = tmp_path / "0000.parquet"
    dest.write_bytes(DATA)
    m.download((tmp_path / "nowhere").as_uri(), dest, SHA)  # a fetch would fail
    assert dest.read_bytes() == DATA


def test_wrong_file_is_fetched_again(tmp_path, source):
    dest = tmp_path / "0000.parquet"
    dest.write_bytes(b"something else")
    m.download(source, dest, SHA)
    assert dest.read_bytes() == DATA


def test_raw_2023_needs_the_summary(tmp_path):
    with pytest.raises(m.FetchError, match="extended-2023-summary.json is missing"):
        m.fetch_2023(summary=tmp_path / "extended-2023-summary.json", dest_dir=tmp_path)


def test_raw_2023_needs_a_checksum_in_the_summary(tmp_path):
    summary = tmp_path / "extended-2023-summary.json"
    summary.write_text(json.dumps({"products": 75000}))
    with pytest.raises(m.FetchError, match="outputs.raw_records.sha256"):
        m.fetch_2023(summary=summary, dest_dir=tmp_path)


def _fake_gh(monkeypatch, tmp_path, asset: bytes) -> tuple[Path, Path, list]:
    """A summary pinning DATA, and a gh that "downloads" `asset`. Returns (summary, dir, calls)."""
    summary = tmp_path / "extended-2023-summary.json"
    summary.write_text(json.dumps(SUMMARY))
    dest_dir = tmp_path / "raw" / "2023"
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        (dest_dir / m.ASSET_2023).write_bytes(asset)
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(m.subprocess, "run", run)
    return summary, dest_dir, calls


def test_raw_2023_keeps_a_verified_download(tmp_path, monkeypatch):
    summary, dest_dir, calls = _fake_gh(monkeypatch, tmp_path, DATA)
    m.fetch_2023(summary=summary, dest_dir=dest_dir)
    assert (dest_dir / m.ASSET_2023).read_bytes() == DATA
    assert calls[0][:6] == ["gh", "release", "download", "data-2023-v1", "--pattern", m.ASSET_2023]


def test_raw_2023_deletes_a_download_with_the_wrong_checksum(tmp_path, monkeypatch):
    summary, dest_dir, _ = _fake_gh(monkeypatch, tmp_path, b"tampered")
    with pytest.raises(m.FetchError, match="sha256"):
        m.fetch_2023(summary=summary, dest_dir=dest_dir)
    assert not (dest_dir / m.ASSET_2023).exists()


def test_raw_2023_reports_a_failed_gh(tmp_path, monkeypatch):
    summary = tmp_path / "extended-2023-summary.json"
    summary.write_text(json.dumps(SUMMARY))
    monkeypatch.setattr(m.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(cmd, 1))
    with pytest.raises(m.FetchError, match="data-2023-v1"):
        m.fetch_2023(summary=summary, dest_dir=tmp_path)

"""Tests for tools/fetch_images.py: the pure parts, plus the fetch loop over a mock transport
(no network; the script is loaded from its path)."""

import asyncio
import hashlib
import importlib.util
import io
import os
import stat
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from PIL import Image

SCRIPT = Path(__file__).resolve().parents[3] / "tools" / "fetch_images.py"


def _load():
    spec = importlib.util.spec_from_file_location("fetch_images", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


m = _load()


def image_bytes(fmt: str, size=(64, 48), mode="RGB", color=(200, 30, 30)) -> bytes:
    """A noisy image, so even small ones clear MIN_BYTES."""
    image = Image.new(mode, size, color)
    noise = Image.effect_noise(size, 60).convert("L")
    if mode == "RGB":
        image = Image.merge("RGB", (noise, image.getchannel("G"), image.getchannel("B")))
    out = io.BytesIO()
    image.save(out, format=fmt)
    return out.getvalue()


JPEG = image_bytes("JPEG")


# --- validation ------------------------------------------------------------------------------


def test_jpeg_is_kept_byte_for_byte():
    assert len(JPEG) >= m.MIN_BYTES
    assert m.validate_image(JPEG) == (JPEG, False)


def test_png_with_transparency_is_converted_onto_white():
    image = Image.new("RGBA", (80, 60), (0, 0, 0, 0))
    image.paste(Image.effect_noise((40, 30), 80).convert("RGBA"), (20, 15))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    data, converted = m.validate_image(buffer.getvalue())
    assert converted is True
    assert data[:3] == m.JPEG_MAGIC
    with Image.open(io.BytesIO(data)) as out:
        assert out.format == "JPEG" and out.mode == "RGB" and out.size == (80, 60)
        assert min(out.getpixel((0, 0))) > 245  # the transparent corner became white


@pytest.mark.parametrize("fmt", ["GIF", "WEBP", "BMP"])
def test_other_formats_are_converted(fmt):
    data, converted = m.validate_image(image_bytes(fmt, size=(120, 90)))
    assert converted is True
    assert Image.open(io.BytesIO(data)).format == "JPEG"


def test_too_small_is_rejected():
    tiny_gif = image_bytes("GIF", size=(1, 1), mode="P", color=0)
    assert len(tiny_gif) < m.MIN_BYTES
    with pytest.raises(m.InvalidImage) as info:
        m.validate_image(tiny_gif)
    assert info.value.reason == "too_small" and not info.value.retryable


def test_non_image_is_rejected():
    page = b"<html><body>" + b"Robot check. " * 100 + b"</body></html>"
    with pytest.raises(m.InvalidImage) as info:
        m.validate_image(page)
    assert info.value.reason == "not_an_image" and not info.value.retryable


def test_truncated_jpeg_is_rejected_and_retryable():
    big = image_bytes("JPEG", size=(300, 300))
    with pytest.raises(m.InvalidImage) as info:
        m.validate_image(big[: len(big) // 2])
    assert info.value.reason == "corrupt_image" and info.value.retryable


def test_is_valid_existing(tmp_path):
    good, small, wrong, missing = (
        tmp_path / n for n in ("good.jpg", "small.jpg", "wrong.jpg", "no.jpg")
    )
    good.write_bytes(JPEG)
    small.write_bytes(JPEG[:100])
    wrong.write_bytes(b"\x89PNG" + b"\0" * 2000)
    assert m.is_valid_existing(good)
    assert not m.is_valid_existing(small)
    assert not m.is_valid_existing(wrong)
    assert not m.is_valid_existing(missing)


# --- retries and pacing ----------------------------------------------------------------------


def test_backoff_schedule_doubles_with_jitter_bounds():
    lows = [m.backoff_delay(n, rand=lambda: 0.0) for n in range(1, 6)]
    highs = [m.backoff_delay(n, rand=lambda: 0.999999) for n in range(1, 6)]
    assert lows == [0.5, 1.0, 2.0, 4.0, 8.0]
    assert highs == pytest.approx([1.0, 2.0, 4.0, 8.0, 16.0], rel=1e-5)


def test_backoff_is_capped_and_never_zero():
    assert m.backoff_delay(30, rand=lambda: 0.999999) == pytest.approx(m.BACKOFF_CAP, rel=1e-5)
    assert m.backoff_delay(30, rand=lambda: 0.0) == m.BACKOFF_CAP / 2
    assert m.backoff_delay(0, rand=lambda: 0.0) == 0.5  # treated as the first failure


def test_parse_retry_after():
    now = datetime(2026, 12, 7, 18, 0, 0, tzinfo=UTC)
    assert m.parse_retry_after("120", now) == 120.0
    assert m.parse_retry_after(" 0 ", now) == 0.0
    assert m.parse_retry_after("Mon, 07 Dec 2026 18:00:30 GMT", now) == 30.0
    assert m.parse_retry_after("Mon, 07 Dec 2026 17:59:00 GMT", now) == 0.0  # in the past
    assert m.parse_retry_after("soon", now) is None
    assert m.parse_retry_after("-5", now) is None
    assert m.parse_retry_after(None, now) is None
    assert m.parse_retry_after("", now) is None


def test_retry_delay_honors_and_caps_retry_after():
    assert m.retry_delay(1, None, rand=lambda: 0.0) == 0.5
    assert m.retry_delay(1, 30.0, rand=lambda: 0.0) == 30.0
    assert m.retry_delay(4, 0.0, rand=lambda: 0.0) == 4.0  # backoff wins when longer
    assert m.retry_delay(1, 10_000.0, rand=lambda: 0.0) == m.RETRY_AFTER_CAP


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (429, True),
        (500, True),
        (503, True),
        (599, True),
        (408, True),
        (200, False),
        (403, False),
        (404, False),
    ],
)
def test_is_trouble_status(status, expected):
    assert m.is_trouble_status(status) is expected


def test_pacer_no_gap_when_healthy():
    pacer = m.Pacer()
    assert [pacer.reserve(100.0) for _ in range(5)] == [0.0] * 5


def test_pacer_widens_on_trouble_and_narrows_on_success():
    pacer = m.Pacer(step=0.5, ceiling=4.0, decay=0.5, floor=0.1)
    pacer.on_trouble(0.0)
    assert pacer.interval == 0.5
    for _ in range(5):
        pacer.on_trouble(0.0)
    assert pacer.interval == 4.0  # capped
    assert [pacer.reserve(10.0) for _ in range(3)] == [0.0, 4.0, 8.0]  # starts are spaced
    for _ in range(5):
        pacer.on_success()
    assert pacer.interval == 0.125  # 4 halved five times, still above the floor
    pacer.on_success()
    assert pacer.interval == 0.0  # 0.0625 is below the floor: back to no gap


def test_pacer_retry_after_pauses_everyone():
    pacer = m.Pacer()
    pacer.on_trouble(now=50.0, retry_after=20.0)
    assert pacer.reserve(55.0) == 15.0
    pacer.on_trouble(now=50.0, retry_after=1e9)
    assert pacer.paused_until == 50.0 + m.RETRY_AFTER_CAP


def test_error_window_trips_only_on_a_full_bad_window():
    window = m.ErrorWindow(size=4, threshold=0.5)
    for trouble in (True, True, False):
        window.add(trouble)
    assert not window.tripped  # not full yet
    window.add(False)
    assert window.tripped  # 2 of 4
    window.add(False)
    assert not window.tripped  # oldest trouble slid out: 1 of 4


# --- bookkeeping -----------------------------------------------------------------------------


def lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def test_ledger_header_once_and_no_repeated_lines_across_runs(tmp_path):
    path = tmp_path / "checksums.tsv"
    ledger = m.Ledger(path, m.CHECKSUM_COLUMNS)
    assert ledger.record("B1", "aa", 10) is True
    assert ledger.record("B1", "aa", 10) is False
    assert ledger.record("B2", "bb", 20) is True
    resumed = m.Ledger(path, m.CHECKSUM_COLUMNS)  # a second run reads the file back
    assert resumed.get("B1") == ("aa", "10")
    assert resumed.record("B1", "aa", 10) is False
    assert lines(path) == ["product_id\tsha256\tbytes", "B1\taa\t10", "B2\tbb\t20"]


def test_ledger_changed_value_last_wins_and_compacts(tmp_path):
    path = tmp_path / "checksums.tsv"
    ledger = m.Ledger(path, m.CHECKSUM_COLUMNS)
    ledger.record("B2", "bb", 20)
    ledger.record("B1", "aa", 10)
    ledger.record("B1", "cc", 11)
    assert m.Ledger(path, m.CHECKSUM_COLUMNS).get("B1") == ("cc", "11")
    ledger.compact()
    assert lines(path) == ["product_id\tsha256\tbytes", "B1\tcc\t11", "B2\tbb\t20"]
    assert not list(tmp_path.glob(".*.tmp"))


def test_ledger_discard_and_sanitize(tmp_path):
    path = tmp_path / "failures.tsv"
    ledger = m.Ledger(path, m.FAILURE_COLUMNS)
    ledger.record("B1", "https://x/1.jpg", "http_404", 1)
    ledger.record("B2", "https://x/2.jpg", "bad\treason\nhere", 5)
    ledger.discard("B1")
    ledger.compact()
    assert lines(path) == [
        "product_id\turl\treason\tattempts",
        "B2\thttps://x/2.jpg\tbad reason here\t5",
    ]


def test_ledger_skips_malformed_lines(tmp_path):
    path = tmp_path / "checksums.tsv"
    path.write_text("product_id\tsha256\tbytes\nB1\taa\t10\ngarbage\n\nB2\tbb\n", encoding="utf-8")
    assert m.Ledger(path, m.CHECKSUM_COLUMNS).entries == {"B1": ("aa", "10")}


def test_ledger_rejects_wrong_arity(tmp_path):
    with pytest.raises(ValueError):
        m.Ledger(tmp_path / "c.tsv", m.CHECKSUM_COLUMNS).record("B1", "aa")


def test_save_atomic_leaves_no_temp_file(tmp_path):
    target = m.save_atomic(tmp_path, "B07KMVJJK7", JPEG)
    assert target == tmp_path / "B07KMVJJK7.jpg"
    assert target.read_bytes() == JPEG
    assert stat.S_IMODE(os.stat(target).st_mode) == 0o644
    assert [p.name for p in tmp_path.iterdir()] == ["B07KMVJJK7.jpg"]


def test_remove_stale_temp_files(tmp_path):
    (tmp_path / ".B1.abc.tmp").write_bytes(b"partial")
    (tmp_path / "B2.jpg").write_bytes(JPEG)
    assert m.remove_stale_temp_files(tmp_path) == 1
    assert [p.name for p in tmp_path.iterdir()] == ["B2.jpg"]


# --- the manifest ----------------------------------------------------------------------------


def write_manifest(
    path: Path, rows: list[tuple[str, str]], extra: bool = True, bom: bool = False
) -> Path:
    header = "product_id,source_row,main_image_url" if extra else "product_id,main_image_url"
    body = [f"{pid},{i},{url}" if extra else f"{pid},{url}" for i, (pid, url) in enumerate(rows)]
    path.write_text(("﻿" if bom else "") + "\n".join([header, *body]) + "\n", encoding="utf-8")
    return path


def test_read_manifest_slices_and_ignores_extra_columns(tmp_path):
    rows = [(f"B00000000{i}", f"https://x/{i}.jpg") for i in range(6)]
    path = write_manifest(tmp_path / "m.csv", rows, bom=True)
    jobs, total = m.read_manifest(path, offset=2, limit=3)
    assert total == 6
    assert jobs == [m.Job(pid, url) for pid, url in rows[2:5]]
    assert m.read_manifest(path, offset=5, limit=10)[0] == [m.Job(*rows[5])]
    assert m.read_manifest(path)[0] == [m.Job(*row) for row in rows]


def test_read_manifest_keeps_first_duplicate_and_empty_urls(tmp_path):
    path = write_manifest(
        tmp_path / "m.csv",
        [("B1", "https://x/1.jpg"), ("B2", ""), ("B1", "https://x/9.jpg")],
        extra=False,
    )
    assert m.read_manifest(path)[0] == [m.Job("B1", "https://x/1.jpg"), m.Job("B2", "")]


def test_read_manifest_rejects_missing_columns(tmp_path):
    path = tmp_path / "m.csv"
    path.write_text("product_id,url\nB1,https://x/1.jpg\n", encoding="utf-8")
    with pytest.raises(ValueError, match="main_image_url"):
        m.read_manifest(path)


@pytest.mark.parametrize("bad_id", ["../etc", "a/b", ".hidden", "", "B1 2"])
def test_read_manifest_rejects_unsafe_ids(tmp_path, bad_id):
    path = write_manifest(tmp_path / "m.csv", [(bad_id, "https://x/1.jpg")], extra=False)
    with pytest.raises(ValueError, match="not safe"):
        m.read_manifest(path)


# --- resume bookkeeping ----------------------------------------------------------------------


def test_plan_sorts_jobs_and_backfills_checksums_once(tmp_path):
    (tmp_path / "B1.jpg").write_bytes(JPEG)  # saved by an earlier run whose checksum line was lost
    (tmp_path / "B3.jpg").write_bytes(b"not a jpeg" * 100)  # invalid: fetch again
    jobs = [
        m.Job("B1", "https://x/1.jpg"),
        m.Job("B2", ""),
        m.Job("B3", "https://x/3.jpg"),
        m.Job("B4", "https://x/4.jpg"),
    ]
    for _ in range(2):  # planning twice must not add a second checksum line
        checksums = m.Ledger(tmp_path / "checksums.tsv", m.CHECKSUM_COLUMNS)
        failures = m.Ledger(tmp_path / "failures.tsv", m.FAILURE_COLUMNS)
        failures.record("B1", "https://x/1.jpg", "timeout", 5)
        stats = m.Stats()
        todo = m.plan(jobs, tmp_path, checksums, failures, stats)
        assert [j.product_id for j in todo] == ["B3", "B4"]
        assert (stats.no_photo, stats.already_had, stats.to_fetch) == (1, 1, 2)
        assert "B1" not in failures  # it is saved, so it is no longer a failure
    assert lines(tmp_path / "checksums.tsv") == [
        "product_id\tsha256\tbytes",
        f"B1\t{hashlib.sha256(JPEG).hexdigest()}\t{len(JPEG)}",
    ]


def test_percentile():
    assert m.percentile([], 50) is None
    assert m.percentile([3.0], 95) == 3.0
    values = [float(i) for i in range(1, 101)]
    assert m.percentile(values, 50) == 50.0
    assert m.percentile(values, 95) == 95.0


# --- the fetch loop over a mock transport ----------------------------------------------------


PNG = image_bytes("PNG", size=(90, 70))


class FakeCDN:
    """Serves fixed answers per path and counts requests."""

    def __init__(self):
        self.calls: dict[str, int] = {}
        self.user_agents: set[str] = set()

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls[path] = self.calls.get(path, 0) + 1
        self.user_agents.add(request.headers["user-agent"])
        n = self.calls[path]
        if path == "/ok.jpg":
            return httpx.Response(200, content=JPEG, headers={"content-type": "image/jpeg"})
        if path == "/gone.jpg":
            return httpx.Response(404, text="Not Found")
        if path == "/flaky.jpg":  # one 503 with Retry-After, then fine
            if n == 1:
                return httpx.Response(503, headers={"retry-after": "0"})
            return httpx.Response(200, content=JPEG)
        if path == "/png.jpg":
            return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
        if path == "/busy.jpg":
            return httpx.Response(429, headers={"retry-after": "0"})
        if path == "/moved.jpg":
            return httpx.Response(301, headers={"location": "https://cdn.test/ok.jpg"})
        if path == "/slow.jpg":
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(500)


def run_fetch(tmp_path, jobs, cdn, max_attempts=3, concurrency=2):
    checksums = m.Ledger(tmp_path / "checksums.tsv", m.CHECKSUM_COLUMNS)
    failures = m.Ledger(tmp_path / "failures.tsv", m.FAILURE_COLUMNS)
    stats = m.Stats(jobs=len(jobs))
    todo = m.plan(jobs, tmp_path, checksums, failures, stats)
    fetcher = m.Fetcher(tmp_path, concurrency, max_attempts, 0, checksums, failures, stats)
    fetcher.pacer = m.Pacer(step=0.0)  # no real waiting in tests
    asyncio.run(fetcher.run(todo, transport=httpx.MockTransport(cdn)))
    checksums.compact()
    failures.compact()
    return stats


@pytest.fixture
def no_backoff(monkeypatch):
    monkeypatch.setattr(m, "retry_delay", lambda *args, **kwargs: 0.0)


def test_fetch_loop_end_to_end_and_resume(tmp_path, no_backoff):
    base = "https://cdn.test"
    jobs = [
        m.Job("OK1", f"{base}/ok.jpg"),
        m.Job("GONE1", f"{base}/gone.jpg"),
        m.Job("FLAKY1", f"{base}/flaky.jpg"),
        m.Job("PNG1", f"{base}/png.jpg"),
        m.Job("BUSY1", f"{base}/busy.jpg"),
        m.Job("MOVED1", f"{base}/moved.jpg"),
        m.Job("SLOW1", f"{base}/slow.jpg"),
        m.Job("NONE1", ""),
        m.Job("BAD1", "ftp://x/1.jpg"),
    ]
    cdn = FakeCDN()
    stats = run_fetch(tmp_path, jobs, cdn)

    assert stats.downloaded == 4 and stats.converted == 1 and stats.no_photo == 1
    assert stats.failed == 4
    assert stats.failure_reasons == {"http_404": 1, "http_429": 1, "timeout": 1, "bad_url": 1}
    assert cdn.calls["/gone.jpg"] == 1  # a 404 is not retried
    assert cdn.calls["/busy.jpg"] == 3 and cdn.calls["/slow.jpg"] == 3  # bounded retries
    assert cdn.calls["/flaky.jpg"] == 2
    assert stats.redirects == 1 and stats.timeouts == 3 and stats.statuses[429] == 3
    assert cdn.user_agents == {m.USER_AGENT}

    for pid in ("OK1", "FLAKY1", "MOVED1"):
        assert (tmp_path / f"{pid}.jpg").read_bytes() == JPEG
    png_saved = (tmp_path / "PNG1.jpg").read_bytes()
    assert png_saved[:3] == m.JPEG_MAGIC
    assert not list(tmp_path.glob(".*.tmp"))

    checksum_lines = lines(tmp_path / "checksums.tsv")
    expected = {
        f"{pid}\t{hashlib.sha256((tmp_path / f'{pid}.jpg').read_bytes()).hexdigest()}\t"
        f"{(tmp_path / f'{pid}.jpg').stat().st_size}"
        for pid in ("OK1", "FLAKY1", "MOVED1", "PNG1")
    }
    assert checksum_lines[0] == "product_id\tsha256\tbytes" and set(checksum_lines[1:]) == expected
    failure_lines = lines(tmp_path / "failures.tsv")
    assert failure_lines[1:] == [
        "BAD1\tftp://x/1.jpg\tbad_url\t0",
        f"BUSY1\t{base}/busy.jpg\thttp_429\t3",
        f"GONE1\t{base}/gone.jpg\thttp_404\t1",
        f"SLOW1\t{base}/slow.jpg\ttimeout\t3",
    ]

    # Resume: saved products are skipped, failures are tried again, nothing is written twice.
    cdn_again = FakeCDN()
    again = run_fetch(tmp_path, jobs, cdn_again)
    assert again.already_had == 4 and again.downloaded == 0 and again.failed == 4
    assert "/ok.jpg" not in cdn_again.calls and cdn_again.calls["/gone.jpg"] == 1
    assert lines(tmp_path / "checksums.tsv") == checksum_lines
    assert lines(tmp_path / "failures.tsv") == failure_lines


def test_fetch_loop_stops_when_errors_spike(tmp_path, no_backoff):
    jobs = [m.Job(f"B{i:03d}", "https://cdn.test/broken.jpg") for i in range(40)]
    checksums = m.Ledger(tmp_path / "checksums.tsv", m.CHECKSUM_COLUMNS)
    failures = m.Ledger(tmp_path / "failures.tsv", m.FAILURE_COLUMNS)
    stats = m.Stats(jobs=len(jobs))
    fetcher = m.Fetcher(tmp_path, 2, 1, 0, checksums, failures, stats)
    fetcher.pacer = m.Pacer(step=0.0)
    fetcher.window = m.ErrorWindow(size=10, threshold=0.5)
    cdn = FakeCDN()
    asyncio.run(
        fetcher.run(
            m.plan(jobs, tmp_path, checksums, failures, stats), transport=httpx.MockTransport(cdn)
        )
    )
    assert stats.stopped
    assert sum(cdn.calls.values()) < len(jobs)  # it stopped instead of trying all 40

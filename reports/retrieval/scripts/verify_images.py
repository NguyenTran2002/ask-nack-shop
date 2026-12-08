# /// script
# requires-python = ">=3.12"
# dependencies = ["pillow>=11"]
# ///
"""Verify a photo folder written by tools/fetch_images.py.

Usage (from the repo root):
    uv run reports/retrieval/scripts/verify_images.py --manifest manifests/project-2020.csv \
        --dir data/images/project

Checks: every checksums.tsv line matches its file's sha256 and size; every file on disk is listed;
every file opens as an image; manifest products are all accounted for (saved, failed, or no photo).
Exit status 1 if any check fails.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import sys
from pathlib import Path

from PIL import Image


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", required=True, type=Path)
    ap.add_argument("--dir", required=True, type=Path)
    a = ap.parse_args()

    with a.manifest.open(newline="") as f:
        rows = list(csv.DictReader(f))
    no_photo = {r["product_id"] for r in rows if not r["main_image_url"].strip()}
    manifest_ids = {r["product_id"] for r in rows}

    with (a.dir / "checksums.tsv").open(newline="") as f:
        sums = {r["product_id"]: r for r in csv.DictReader(f, delimiter="\t")}
    with (a.dir / "failures.tsv").open(newline="") as f:
        failed = {r["product_id"]: r for r in csv.DictReader(f, delimiter="\t")}
    on_disk = {p.stem: p for p in a.dir.glob("*.jpg")}

    problems: list[str] = []
    bad_sum = bad_size = bad_image = 0
    sizes: list[int] = []
    for pid, r in sums.items():
        p = on_disk.get(pid)
        if p is None:
            problems.append(f"listed but missing on disk: {pid}")
            continue
        data = p.read_bytes()
        sizes.append(len(data))
        if hashlib.sha256(data).hexdigest() != r["sha256"]:
            bad_sum += 1
            problems.append(f"sha256 mismatch: {pid}")
        if len(data) != int(r["bytes"]):
            bad_size += 1
            problems.append(f"size mismatch: {pid}")
        try:
            with Image.open(p) as im:
                im.load()
        except Exception as e:  # noqa: BLE001
            bad_image += 1
            problems.append(f"does not open as image: {pid} ({e})")

    unlisted = set(on_disk) - set(sums)
    unknown = set(on_disk) - manifest_ids
    unaccounted = manifest_ids - set(sums) - set(failed) - no_photo
    overlap = set(sums) & set(failed)
    problems += [f"on disk but not in checksums.tsv: {p}" for p in sorted(unlisted)]
    problems += [f"on disk but not in manifest: {p}" for p in sorted(unknown)]
    problems += [f"manifest product unaccounted for: {p}" for p in sorted(unaccounted)]
    problems += [f"both saved and failed: {p}" for p in sorted(overlap)]

    print(f"manifest products     {len(manifest_ids):>7,}")
    print(f"  no photo            {len(no_photo):>7,}")
    print(f"  saved (checksums)   {len(sums):>7,}")
    print(f"  failed              {len(failed):>7,}")
    print(f"files on disk         {len(on_disk):>7,}")
    print(f"sha256 mismatches     {bad_sum:>7,}")
    print(f"size mismatches       {bad_size:>7,}")
    print(f"unreadable images     {bad_image:>7,}")
    if sizes:
        print(
            f"total {sum(sizes) / 1e6:,.1f} MB; mean {sum(sizes) / len(sizes) / 1e3:.1f} KB; "
            f"min {min(sizes):,} B; max {max(sizes) / 1e3:.1f} KB"
        )
    print("OK" if not problems else f"{len(problems)} problem(s):")
    for p in problems[:20]:
        print("  ", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())

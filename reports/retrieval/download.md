# Photo download: 2020 catalog and a setting for the 2023 run

Retrieval seat (Adi). Measured Monday, December 7, 2026, on Adi's machine and network, with the
lead's `tools/fetch_images.py` (unchanged). Everything under `data/` is git-ignored.

## Result

All reachable 2020 main photos are on disk in `data/images/project/<product_id>.jpg`, with
`checksums.tsv` and `failures.tsv` beside them.

| | This machine | Nguyen's machine |
| --- | --- | --- |
| Manifest products (`manifests/project-2020.csv`) | 10,001 | 10,001 |
| No photo in the manifest | 12 | 12 |
| Downloaded | **9,962** | 9,962 |
| Dead links (all HTTP 404) | **27** | 27 |
| Bytes per photo (mean) | 34.5 KB (343.5 MB total) | about 35 KB |
| Photos converted to JPEG | 0 | not stated |
| 429s, 5xx | 0, 0 | no throttling |
| Run time at concurrency 2 | 316 s (31.6 photos/s) | about 4 minutes |

The counts match Nguyen's run exactly. The 27 dead links are listed in `failures.tsv` (product,
URL, reason).

## Verification

`reports/retrieval/scripts/verify_images.py` (run with `uv run`, see its header):

- 9,962 files on disk, 9,962 lines in `checksums.tsv`; **0** sha256 mismatches, **0** size
  mismatches, **0** files that fail to open as an image.
- Every manifest product is accounted for exactly once: 9,962 saved + 27 failed + 12 with no photo
  = 10,001. No file is both saved and failed; no stray files.
- File sizes: min 2,891 B, mean 34.5 KB, max 129.5 KB.

## Concurrency trials (this machine)

Each trial: 400 photos from its own slice of the 2020 manifest (`--offset`/`--limit`), its own
scratch folder and `--stats-json`, run one after another. The three slices differ, so no trial
benefited from another's files.

| Concurrency | Slice (offset) | Time | Photos/s | Mean bytes/photo | Failed | Retries | Timeouts / conn. errors | 429 / 5xx | Latency p50 / p95 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 2 | 1,000 | 7.5 s | 53.1 | 34.8 KB | 0 | 0 | 0 / 0 | 0 / 0 | 0.03 s / 0.04 s |
| 4 | 3,000 | 3.8 s | 104.2 | 33.4 KB | 0 | 0 | 0 / 0 | 0 / 0 | 0.03 s / 0.05 s |
| 8 | 5,000 | 2.0 s | 202.0 | 34.1 KB | 2 (404) | 0 | 0 / 0 | 0 / 0 | 0.03 s / 0.05 s |

- Throughput doubled each time concurrency doubled, and latency did not move. Nothing throttled.
- The two failures at concurrency 8 are products already in the full run's `failures.tsv`
  (B07N3BDHSG, B07PRPC1JM): dead links, not a concurrency effect.

## What the trials do not show

- **They are short.** 2 to 8 seconds each. A server that throttles after a few thousand requests
  would not show up. The full 2020 run (concurrency 2, 9,989 requests) is the only sustained
  evidence, and it did slow down: about 50 photos/s for the first 3,500 photos, then only about
  15 to 30 photos/s between roughly 3,500 and 6,500 (per 500-photo block, from the progress
  timestamps), back to about 50 photos/s by 7,000. The whole run averaged 31.6 photos/s, with 2
  timeouts, 2 connection errors and 4 retries. No 429s. I don't know whether the cause was the host or my own
  network; the tool's backoff handled it without help.
- **The trials are not a prediction of the 2023 run's speed**, only of how this host reacts to
  more parallel requests. Photos in these slices were also fetched once already in the full run,
  which may have warmed a CDN cache; I could not check that.
- **2023 photo size is an assumption.** About 75,000 photos at about 34.5 KB is about 2.6 GB. If
  the 2023 hosts or sizes differ, rerun this check on a few hundred of them first.

## Recommendation for the 2023 run (75,000 photos)

**Use `--concurrency 4`.**

- **Time:** about 12 minutes at the trial rate (104 photos/s). If a slowdown like the 2020 run's
  repeats (it averaged 31.6 photos/s at concurrency 2, so roughly 60 at concurrency 4 if that
  scaled; a guess), about 21 minutes. Concurrency 2 would take about 25 to 40 minutes.
  Concurrency 8 is faster still (about 6 minutes at 202 photos/s) but rests on 2 seconds of
  evidence.
- **Why not 8:** it is the tool's maximum, the project asks us to be polite to every host, and
  saving a few minutes is not worth risking throttling or a ban that would stall the whole job.
  Priority is quality, then cost, then speed.
- **Why not 2:** concurrency 4 showed the same clean behaviour for half the time.
- **Safety:** the tool is resumable. If the log shows 429s or the run stops early (exit status 2),
  rerun at concurrency 2 and it continues where it left off. Exit status 1 only means some links
  were dead.

Command (once `manifests/extended-2023.csv` lands):

```bash
uv run tools/fetch_images.py --manifest manifests/extended-2023.csv --out data/images/extended \
  --concurrency 4 --progress-every 2500 --stats-json data/images/extended-fetch-stats.json
```

Disk: about 2.6 GB expected for 2023; about 800 GB were free here before the 2020 download.

## Notes for the lead

None: the tool worked as documented and needed no change.

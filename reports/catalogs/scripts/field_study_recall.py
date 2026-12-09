"""The field-combination study, scored: Recall@k of each document variant on the 2020 catalog.

The nine variants are `nackshop.catalogs.field_study.VARIANTS` (plan:
reports/catalogs/field-study-plan.md), plus one follow-up (`FOLLOW_UP`). Only the document text
changes between them: one model (Voyage `voyage-multimodal-3.5`), one dimension (512,
reports/retrieval/recall.md), one query set, exact cosine over the whole catalog (no Atlas). Each
variant is scored on the **document index alone** (the plan's "text channel only"): the photo
vector is the same for every variant.

Queries (`--queries`, a JSONL file of {"id": <target product>, "query": <text>, "shows_product"}):
the text queries are written from a product's photo by a model that sees no catalog text, so no
field is favoured by construction. Photo queries are the products' own main photos, searched
against the document index alone (the photo's own vector is not in that index); they show how well
each variant's text describes what the product looks like, which is the part of a photo search the
document carries.

Scoring follows the Retrieval seat's harness (`nackshop.retrieval.evaluation`): lenient (the
headline) counts a product with the same baseline (v04) document text as the target as a hit
(recall.py's tie rule for the document index, on the layout the study began with, held fixed
across variants so no variant gets a looser rule); strict needs the target itself. Products whose
main photo is byte-identical to another's are left out of both query sets (no search can tell them
apart). Each variant is compared with the baseline (v04) and with the best variant by a paired
bootstrap over the same queries.

Vectors are cached (`nackshop.retrieval.build.EmbeddingCache`, the build runner's cache, same keys),
so a re-run pays only for what is new, and the winner's document vectors can seed the real build.
Voyage use is logged per variant and capped at `STUDY_CAP` of the free allowance in all.

Run from the repo root (reads VOYAGE_API_KEY from .env; never prints it), with
S=reports/catalogs/scripts/field_study_recall.py:
    uv run python $S sample --cache DIR
    uv run python $S sheets --cache DIR --out SHEETS
    uv run python $S embed-docs --cache DIR
    uv run python $S embed-queries --cache DIR --queries Q
    uv run python $S embed-photos --cache DIR
    uv run python $S score --cache DIR --queries Q --out TABLES
    uv run python $S handcheck --cache DIR [--variant v09_all]
"""

import argparse
import csv
import io
import json
import logging
import random
import re
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

from nackshop.catalogs.document import render_document
from nackshop.catalogs.field_study import BASELINE
from nackshop.catalogs.field_study import VARIANTS as PLANNED
from nackshop.config import get_settings
from nackshop.contracts.colors import COLORS
from nackshop.retrieval.build import (
    FREE_PIXELS,
    FREE_TEXT_TOKENS,
    CachedEmbedder,
    EmbeddingCache,
    load_colors,
    load_records,
    photo_reader,
)
from nackshop.retrieval.embedder import MODEL, VoyageEmbedder
from nackshop.retrieval.evaluation import KS, Result, score, table

DIM = 512
STUDY_CAP = 0.10  # the most of the free allowance the whole study may use, per resource
SEED = 32027
N_PHOTO_QUERIES = 2000
N_TEXT_QUERIES = 600
BATCH = 128
BOOTSTRAP = 2000
COLOR_WORDS = {*COLORS, "grey", "navy", "tan", "cream", "teal", "maroon", "rainbow", "bronze"}
# A follow-up outside the nine planned variants, built from their results: the baseline plus the
# two fields that helped (description, color), plus brand (empty in 2020, so unmeasured here; kept
# for the 2023 range), without the fields that did not help (specs, price, age).
FOLLOW_UP = {
    "v10_plus_description_color": ("title", "category", "about", "description", "color", "brand"),
}
VARIANTS = {**PLANNED, **FOLLOW_UP}

log = logging.getLogger("field_study")


# --- shared -------------------------------------------------------------------------------------


def catalog():
    """The 2020 records (in product-ID order), their color rows and the photo reader."""
    data_dir = get_settings().data_dir
    records = sorted(load_records("project-2020", data_dir), key=lambda r: r.id)
    colors = {c.product_id: c for c in load_colors(Path("manifests/colors-project-2020.jsonl"))}
    return records, colors, photo_reader("project-2020", data_dir)


def unique_photo_products(records) -> list[str]:
    """Products with a main photo that no other product shares (byte-identical photos can't be
    told apart by any search), from the photo download's checksums."""
    with open(get_settings().data_dir / "images/project/checksums.tsv", newline="") as f:
        sha = {row["product_id"]: row["sha256"] for row in csv.DictReader(f, delimiter="\t")}
    count = Counter(sha.values())
    ids = {r.id for r in records}
    return sorted(pid for pid, digest in sha.items() if pid in ids and count[digest] == 1)


def read_usage(cache_dir: Path) -> dict:
    path = cache_dir / "usage.json"
    return json.loads(path.read_text()) if path.exists() else {"steps": {}}


def add_usage(cache_dir: Path, step: str, used: dict) -> None:
    usage = read_usage(cache_dir)
    before = usage["steps"].get(step, {})
    usage["steps"][step] = {k: before.get(k, 0) + used.get(k, 0) for k in set(before) | set(used)}
    usage["total"] = {
        k: sum(s.get(k, 0) for s in usage["steps"].values())
        for k in ("text_tokens", "image_pixels", "requests", "retries")
    }
    (cache_dir / "usage.json").write_text(json.dumps(usage, indent=2, sort_keys=True))


def embedder(cache_dir: Path) -> tuple[CachedEmbedder, VoyageEmbedder, EmbeddingCache]:
    """A cached Voyage embedder whose cap is what is left of the study's share."""
    key = get_settings().voyage_api_key
    if key is None:
        raise SystemExit("VOYAGE_API_KEY is not set in .env")
    total = read_usage(cache_dir).get("total", {})
    voyage = VoyageEmbedder(key.get_secret_value(), dim=DIM)
    cache = EmbeddingCache(cache_dir / f"{MODEL}-{DIM}.sqlite", model=MODEL, dim=DIM)
    cached = CachedEmbedder(
        voyage,
        cache,
        token_cap=int(FREE_TEXT_TOKENS * STUDY_CAP) - total.get("text_tokens", 0),
        pixel_cap=int(FREE_PIXELS * STUDY_CAP) - total.get("image_pixels", 0),
    )
    return cached, voyage, cache


def delta(after: dict, before: dict) -> dict:
    return {k: after.get(k, 0) - before.get(k, 0) for k in after}


def normalized(vectors: np.ndarray) -> np.ndarray:
    return vectors / np.maximum(np.linalg.norm(vectors, axis=1, keepdims=True), 1e-12)


# --- steps --------------------------------------------------------------------------------------


def cmd_sample(args) -> None:
    """Seeded samples: products whose main photo is a photo query, and the first of them, whose
    photo a model turns into a text query."""
    records, _, _ = catalog()
    pool = unique_photo_products(records)
    random.Random(SEED).shuffle(pool)
    sample = {"photo": sorted(pool[:N_PHOTO_QUERIES]), "text": pool[:N_TEXT_QUERIES]}
    args.cache.mkdir(parents=True, exist_ok=True)
    (args.cache / "sample.json").write_text(json.dumps(sample, indent=1))
    print(
        f"{len(pool):,} products with a unique main photo; sampled {N_PHOTO_QUERIES:,} photo "
        f"queries and {N_TEXT_QUERIES:,} text-query photos"
    )


def cmd_sheets(args) -> None:
    """Contact sheets of the text-query photos, numbered, with no catalog text, for whoever
    writes the queries; sheet_index.json maps each number back to its product."""
    photos_for_text = json.loads((args.cache / "sample.json").read_text())["text"]
    _, _, image_for = catalog()
    args.out.mkdir(parents=True, exist_ok=True)
    cols, rows, cell = 6, 5, 250
    index: dict[str, str] = {}
    sheets = 0
    for start in range(0, len(photos_for_text), cols * rows):
        sheet = Image.new("RGB", (cols * cell, rows * cell), "white")
        draw = ImageDraw.Draw(sheet)
        for i, pid in enumerate(photos_for_text[start : start + cols * rows]):
            photo = Image.open(io.BytesIO(image_for(pid))).convert("RGB")
            photo.thumbnail((cell - 8, cell - 22))
            x, y = (i % cols) * cell, (i // cols) * cell
            sheet.paste(photo, (x + 4, y + 20))
            draw.rectangle([x, y, x + cell - 1, y + cell - 1], outline=(180, 180, 180))
            draw.text((x + 4, y + 4), str(start + i), fill=(200, 0, 0))
            index[str(start + i)] = pid
        sheet.save(args.out / f"sheet-{sheets:02d}.png")
        sheets += 1
    (args.out / "sheet_index.json").write_text(json.dumps(index, indent=1))
    print(f"wrote {sheets} sheets to {args.out}")


def cmd_embed_docs(args) -> None:
    records, colors, _ = catalog()
    cached, voyage, cache = embedder(args.cache)
    try:
        for name in args.variants or list(VARIANTS):
            out = args.cache / f"docs-{name}.npy"
            if out.exists():
                print(f"{name}: already embedded")
                continue
            texts = [render_document(r, colors.get(r.id), VARIANTS[name]) for r in records]
            before = voyage.usage()
            vectors: list[list[float]] = []
            for start in range(0, len(texts), BATCH):
                vectors += cached.embed_documents(texts[start : start + BATCH])
            used = delta(voyage.usage(), before)
            add_usage(args.cache, f"docs:{name}", used)
            np.save(out, np.asarray(vectors, dtype=np.float32))
            print(
                f"{name}: {len(texts):,} documents, {sum(map(len, texts)):,} characters; "
                f"Voyage {used.get('text_tokens', 0):,} tokens in {used.get('requests', 0)} "
                f"requests ({used.get('retries', 0)} retries)",
                flush=True,
            )
        (args.cache / "ids.json").write_text(json.dumps([r.id for r in records]))
    finally:
        cache.close()


def read_queries(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return [r for r in rows if r.get("shows_product", True) and r.get("query")]


def cmd_embed_queries(args) -> None:
    queries = read_queries(args.queries)
    cached, voyage, cache = embedder(args.cache)
    try:
        before = voyage.usage()
        vectors = [cached.embed_query(q["query"]) for q in queries]
        used = delta(voyage.usage(), before)
        add_usage(args.cache, f"queries:{args.queries.stem}", used)
        np.save(args.cache / f"textq-{args.queries.stem}.npy", np.asarray(vectors, np.float32))
        print(f"{len(queries)} queries; Voyage {used.get('text_tokens', 0):,} tokens")
    finally:
        cache.close()


def cmd_embed_photos(args) -> None:
    photo_ids = json.loads((args.cache / "sample.json").read_text())["photo"]
    _, _, image_for = catalog()
    cached, voyage, cache = embedder(args.cache)
    try:
        before = voyage.usage()
        vectors: list[list[float]] = []
        for start in range(0, len(photo_ids), 32):
            vectors += cached.embed_images([image_for(p) for p in photo_ids[start : start + 32]])
            if start % 320 == 0:
                print(f"photos {start + 32:,}/{len(photo_ids):,}", flush=True)
        used = delta(voyage.usage(), before)
        add_usage(args.cache, "photos", used)
        np.save(args.cache / "photoq.npy", np.asarray(vectors, dtype=np.float32))
        print(f"{len(photo_ids):,} photos; Voyage {used.get('image_pixels', 0):,} pixels")
    finally:
        cache.close()


def cmd_handcheck(args) -> None:
    """The plan's hand check (step 4): ten documents of one variant, nine drawn at random (seeded)
    and one sparse one (drawn from the documents with the fewest lines), printed for a person to
    read."""
    records, colors, _ = catalog()
    fields = VARIANTS[args.variant]
    docs = {r.id: render_document(r, colors.get(r.id), fields) for r in records}
    rng = random.Random(SEED)
    picks = rng.sample(records, 9)
    fewest = min(docs[r.id].count("\n") for r in records)
    sparse = [r for r in records if docs[r.id].count("\n") == fewest and r not in picks]
    picks.append(rng.choice(sparse))
    print(f"{args.variant}: {len(sparse)} documents with the fewest lines ({fewest + 1})")
    for record in picks:
        text = docs[record.id]
        lines = text.count("\n") + 1
        print(f"===== {record.id} ({len(text):,} chars, {lines} lines)")
        print(text if len(text) <= 900 else text[:900] + f" [... {len(text) - 900:,} more chars]")


# --- scoring ------------------------------------------------------------------------------------


def ranks(
    queries: np.ndarray, docs: np.ndarray, targets: list[int], ties: list[np.ndarray]
) -> tuple[list[int], list[int]]:
    """Strict and lenient 1-based ranks over the whole catalog (equal scores break by product
    ID, the column order)."""
    order = np.argsort(-(queries @ docs.T), axis=1, kind="stable")
    position = np.empty_like(order)
    rows = np.arange(order.shape[0])[:, None]
    position[rows, order] = np.arange(order.shape[1])[None, :]
    strict = [int(position[i, t]) + 1 for i, t in enumerate(targets)]
    lenient = [int(position[i, group].min()) + 1 for i, group in enumerate(ties)]
    return strict, lenient


def per_query(ranks_: list[int]) -> dict[str, np.ndarray]:
    r = np.asarray(ranks_)
    out = {f"R@{k}": (r <= k).astype(float) for k in KS}
    out["MRR"] = 1.0 / r
    return out


def paired(a: list[int], b: list[int], seed: int = SEED) -> dict[str, tuple[float, float, float]]:
    """Mean difference (a - b) and its 95% paired-bootstrap interval, per metric."""
    pa, pb = per_query(a), per_query(b)
    picks = np.random.default_rng(seed).integers(0, len(a), size=(BOOTSTRAP, len(a)))
    out = {}
    for metric in pa:
        diff = pa[metric] - pb[metric]
        boot = np.sort(diff[picks].mean(axis=1))
        out[metric] = (
            float(diff.mean()),
            float(boot[int(0.025 * BOOTSTRAP)]),
            float(boot[int(0.975 * BOOTSTRAP) - 1]),
        )
    return out


def diff_table(results: dict[str, Result], against: str, which: str = "lenient") -> str:
    base = getattr(results[against], f"{which}_ranks")
    lines = [
        f"| Variant (minus {against}) | ΔRecall@1 | ΔRecall@5 | ΔRecall@10 | ΔMRR |",
        "| --- | --- | --- | --- | --- |",
    ]
    for name, result in results.items():
        if name == against:
            continue
        d = paired(getattr(result, f"{which}_ranks"), base)
        cells = [f"{m:+.3f} ({lo:+.3f} to {hi:+.3f})" for m, lo, hi in d.values()]
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def evaluate_set(
    query_vectors: np.ndarray, target_ids: list[str], args, ids: list[str], ties_of
) -> dict[str, Result]:
    slot = {pid: i for i, pid in enumerate(ids)}
    targets = [slot[t] for t in target_ids]
    groups = [np.asarray([slot[p] for p in ties_of[t]]) for t in target_ids]
    q = normalized(query_vectors)
    results: dict[str, Result] = {}
    for name in VARIANTS:
        if not (args.cache / f"docs-{name}.npy").exists():
            continue  # a follow-up not embedded
        docs = normalized(np.load(args.cache / f"docs-{name}.npy"))
        strict, lenient = ranks(q, docs, targets, groups)
        results[name] = Result(
            strict=score(strict),
            lenient=score(lenient),
            strict_ranks=strict,
            lenient_ranks=lenient,
        )
    return results


def best_of(results: dict[str, Result]) -> str:
    return max(results, key=lambda n: (results[n].lenient.recall[5], results[n].lenient.mrr))


def keep_within_noise(results: dict[str, Result], lengths: dict[str, float]) -> list[str]:
    """The plan's rule: variants whose Recall@5 and MRR are within noise of the best (the paired
    95% interval of variant - best reaches zero for both), then fewest fields, then shortest."""
    best = best_of(results)
    kept = []
    for name, result in results.items():
        d = paired(result.lenient_ranks, results[best].lenient_ranks)
        if d["R@5"][2] >= 0 and d["MRR"][2] >= 0:
            kept.append(name)
    return sorted(kept, key=lambda n: (len(VARIANTS[n]), lengths[n]))


def rule_section(title: str, results: dict[str, Result], lengths: dict[str, float]) -> str:
    best = best_of(results)
    kept = keep_within_noise(results, lengths)
    return (
        f"### {title}\n\nBest: {best}. Within noise of it on Recall@5 and MRR, fewest fields "
        "then shortest first: "
        + ", ".join(f"{n} ({len(VARIANTS[n])} fields, {lengths[n]:.0f} chars)" for n in kept)
        + "\n\n"
        + diff_table(results, best)
    )


def cmd_score(args) -> None:
    records, colors, _ = catalog()
    ids = json.loads((args.cache / "ids.json").read_text())
    assert ids == [r.id for r in records], "the catalog changed since the documents were embedded"
    # Ties by the baseline's text, written out so the tables don't move when DEFAULT_FIELDS does
    default_text = {r.id: render_document(r, None, VARIANTS[BASELINE]) for r in records}
    by_text: dict[str, list[str]] = {}
    for pid, text in default_text.items():
        by_text.setdefault(text, []).append(pid)
    ties_of = {pid: by_text[text] for pid, text in default_text.items()}
    lengths = {
        name: float(np.mean([len(render_document(r, colors.get(r.id), f)) for r in records]))
        for name, f in VARIANTS.items()
    }
    sections: list[str] = []

    queries = read_queries(args.queries)
    text_vectors = np.load(args.cache / f"textq-{args.queries.stem}.npy")
    text_targets = [q["id"] for q in queries]
    text_results = evaluate_set(text_vectors, text_targets, args, ids, ties_of)
    sections.append(f"## Text queries ({len(queries)}), document index")
    sections.append("### Lenient (headline)\n\n" + table(text_results, which="lenient"))
    sections.append("### Strict\n\n" + table(text_results, which="strict"))
    sections.append(
        "### Paired difference against the baseline, lenient\n\n"
        + diff_table(text_results, BASELINE)
    )
    sections.append(rule_section("The plan's rule on the text queries", text_results, lengths))

    colored = [
        i
        for i, q in enumerate(queries)
        if set(re.findall(r"[a-z]+", q["query"].lower())) & COLOR_WORDS
    ]
    plain = [i for i in range(len(queries)) if i not in set(colored)]
    for label, subset in (("that name a color", colored), ("that name no color", plain)):
        sub = evaluate_set(
            text_vectors[subset], [text_targets[i] for i in subset], args, ids, ties_of
        )
        sections.append(
            f"### Text queries {label} ({len(subset)})\n\n"
            + table(sub, which="lenient")
            + "\n\n"
            + diff_table(sub, BASELINE)
        )

    photo_ids = json.loads((args.cache / "sample.json").read_text())["photo"]
    photo_vectors = np.load(args.cache / "photoq.npy")
    photo_results = evaluate_set(photo_vectors, photo_ids, args, ids, ties_of)
    sections.append(f"## Photo queries ({len(photo_ids)}, the main photo), document index")
    sections.append("### Lenient\n\n" + table(photo_results, which="lenient"))
    sections.append("### Strict\n\n" + table(photo_results, which="strict"))
    sections.append(
        "### Paired difference against the baseline, lenient\n\n"
        + diff_table(photo_results, BASELINE)
    )
    sections.append(rule_section("The plan's rule on the photo queries", photo_results, lengths))

    sections.append(
        "## Mean document length (characters)\n\n"
        + "\n".join(f"- {name}: {length:.0f}" for name, length in lengths.items())
    )
    usage = read_usage(args.cache)
    sections.append("## Voyage use\n\n```json\n" + json.dumps(usage, indent=2) + "\n```")
    text = "\n\n".join(sections) + "\n"
    print(text)
    if args.out:
        args.out.write_text(text)


def main() -> None:
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    names = (
        "sample",
        "sheets",
        "embed-docs",
        "embed-queries",
        "embed-photos",
        "score",
        "handcheck",
    )
    for name in names:
        p = sub.add_parser(name)
        p.add_argument("--cache", type=Path, required=True)
        if name == "sheets":
            p.add_argument("--out", type=Path, required=True)
        if name == "embed-docs":
            p.add_argument("--variants", nargs="+", choices=list(VARIANTS))
        if name in ("embed-queries", "score"):
            p.add_argument("--queries", type=Path, required=True)
        if name == "score":
            p.add_argument("--out", type=Path)
        if name == "handcheck":
            p.add_argument("--variant", default="v09_all", choices=list(VARIANTS))
    args = ap.parse_args()
    {
        "sample": cmd_sample,
        "sheets": cmd_sheets,
        "embed-docs": cmd_embed_docs,
        "embed-queries": cmd_embed_queries,
        "embed-photos": cmd_embed_photos,
        "score": cmd_score,
        "handcheck": cmd_handcheck,
    }[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())

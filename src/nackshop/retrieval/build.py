"""The index build runner: one real catalog into its Atlas database (`build_index` on real data).

    uv run python -m nackshop.retrieval.build --catalog project-2020 --dry-run
    uv run python -m nackshop.retrieval.build --catalog project-2020 --yes
    make index CATALOG=project-2020 [DIM=512] [DRY_RUN=1] [LIMIT=N] [YES=1]

It builds the catalog's records with the Catalogs seat's builders, renders each document with
`render_document` and the current `DEFAULT_FIELDS`, embeds with `VoyageEmbedder` (512 dimensions by
default, `reports/retrieval/recall.md`) and calls `build_index` into the catalog's database:
`adsp32027_project` on cluster A (`MONGO_URI_PROJECT`) or `adsp32027_extended` on cluster B
(`MONGO_URI_EXTENDED`).

**Safe to re-run, over a local embedding cache.** Every vector Voyage returns is written at once to
`data/embeddings/cache/<model>-<dim>.sqlite`, keyed by the model, the dimension, the input type and
the exact text or photo bytes. A build runs in two phases:

1. **Embed** every document and photo into the cache. This is where the Voyage time goes (hours at
   a low rate limit), and it touches no database. A run that stops here (a crash, a lost
   connection, the usage cap) loses no paid work: the next run embeds only what is missing. A
   field change re-embeds the documents only; photos come from the cache.
2. **Write**, reading every vector from the cache:
   - **Staged** (when two copies fit the storage budget, as the 2020 catalog does):
     `build_index` writes the new catalog beside the live one (`products_next`, `vectors_next`)
     while the live catalog keeps serving. Then the swap: the old search indexes are dropped (and
     Atlas confirms), the new collections are renamed over the old ones, and the search indexes
     are created on them. Shoppers lose search only during the swap: the drop, the renames and
     the index builds, usually minutes.
   - **In place** (when two copies don't fit): the old search indexes and collections are dropped
     first, then `build_index` writes, then the search indexes are created. Search is down for
     the whole write.

**When phase 2 fails** (an error or Ctrl-C), the runner repairs what it can, says plainly what the
database holds, and prints the command that finishes the build from the cache (nothing is embedded
again):
- during the staged write: the live catalog was never touched, and the staging collections are
  dropped;
- during the swap, before any data moved: the old search indexes are recreated, so the old catalog
  serves again;
- after the data moved: the remaining renames and the search indexes are finished, and only if
  that fails too does the database stay unsearchable;
- during an in-place write: the database holds part of the new catalog and no search index.

A running API keeps its startup view of the catalogs (F44), so during a rebuild's swap it answers
searches with nothing; for a rebuild while shoppers use the store, set `RETRIEVER=fixture` or keep
the API down for the swap, and restart it after.

The search-index drop waits for Atlas, so new indexes never meet an old one of the same name or
pass the free tier's 3 per cluster (dropping a collection removes its search indexes only
asynchronously). Building into a separate database is not possible on the free tier for the same
reason: its two extra search indexes would make 4.

**Refusals, checked before anything is embedded or written:**
- Voyage usage: a run whose projected use (the vectors not yet cached) would exceed
  `USAGE_CAP` (25%) of the free allowance stops, and the embedder stops again during the run if
  the measured use would cross it. The cap is per run; what the account already used is on
  Voyage's dashboard.
- Storage: a layout whose stored data (BSON documents plus an allowance for their `_id` indexes,
  in the target database only) would exceed `STORAGE_BUDGET_MB` (350 MB per cluster,
  ARCHITECTURE.md Section 6) is refused. The check measures the real layout (`schema`), so it
  follows any change to it.
- A real build needs `--yes`: it replaces the catalog that the live API reads.
- `--limit N` (the first N records) is allowed only with `--dry-run`, so a trial can never replace
  the live catalog with part of it.

`--dry-run` embeds nothing, connects to nothing and needs no key: it reports the counts, what is
cached, the projected Voyage use and the projected storage.
"""

import argparse
import hashlib
import io
import logging
import math
import sqlite3
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import bson
import numpy as np
from PIL import Image
from pymongo.database import Database
from pymongo.errors import PyMongoError
from pymongo.operations import SearchIndexModel

from nackshop.catalogs.document import DEFAULT_FIELDS, DocField, render_document
from nackshop.config import DB_EXTENDED, DB_PROJECT, Settings, get_settings
from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.ids import image_path
from nackshop.contracts.products import Catalog, ProductRecord
from nackshop.contracts.retrieval import Embedder, IndexStats
from nackshop.retrieval.embedder import MODEL
from nackshop.retrieval.index import build_index
from nackshop.retrieval.schema import PRODUCTS, VECTORS, product_document, vector_document

log = logging.getLogger("nackshop.retrieval.build")

# Voyage's free allowance per account for voyage-multimodal-3.5, from Voyage's pricing page
# (checked 2026-12-09): the first 200M text tokens and 150B pixels are free. Beyond it: $0.12 per
# million tokens, $0.60 per billion pixels.
FREE_TEXT_TOKENS = 200_000_000
FREE_PIXELS = 150_000_000_000
USAGE_CAP = 0.25  # the most of the free allowance one build may use, per resource
STORAGE_BUDGET_MB = 350.0  # per cluster (ARCHITECTURE.md Section 6); the free tier stops at 512
INDEX_BYTES_PER_DOC = 40  # about what each stored document adds to its collection's `_id` index
DIMENSIONS = (256, 512, 1024, 2048)  # what voyage-multimodal-3.5 returns (Voyage's docs)
DEFAULT_DIM = 512  # the Retrieval seat's decision (reports/retrieval/recall.md)
# Voyage's own count came out about 1.5-1.7% above characters / 4 on the 2020 documents (the field
# study, December 9: 0.17M tokens for titles alone, 3.57M for every field). This overhead per
# document keeps the projection above it for documents up to about 2,400 characters on average.
TOKEN_OVERHEAD = 10
INDEX_DROP_TIMEOUT_S = 600.0
SEARCH_INDEX_TIMEOUT_S = 1800.0  # building a catalog's search indexes on Atlas takes minutes
STAGING_SUFFIX = "_next"  # the staged write's collections: products_next, vectors_next
BUILD_INFO = "build_info"  # one document, `_id` "current": what the live index was built from
CACHE_DIR = Path("embeddings/cache")  # under the data directory


@dataclass(frozen=True)
class Target:
    """Where a catalog comes from and goes to."""

    catalog: Catalog
    database: str
    uri_setting: str  # the Settings field holding the cluster's connection string
    colors: Path


TARGETS: dict[Catalog, Target] = {
    "project-2020": Target(
        "project-2020", DB_PROJECT, "mongo_uri_project", Path("manifests/colors-project-2020.jsonl")
    ),
    "extended-2023": Target(
        "extended-2023",
        DB_EXTENDED,
        "mongo_uri_extended",
        Path("manifests/colors-extended-2023.jsonl"),
    ),
}


class UsageCapReached(Exception):
    """The next Voyage call would take this run past its usage cap. Vectors so far are cached."""


class BuildFailed(Exception):
    """A build stopped. The message says plainly what the catalog's database holds now; `cause`
    names the error; `interrupted` is True for Ctrl-C."""

    def __init__(self, state: str, error: BaseException):
        super().__init__(state)
        self.state = state
        self.cause = error_text(error)
        self.interrupted = isinstance(error, KeyboardInterrupt)


def error_text(error: BaseException) -> str:
    """An error, short and safe to print: a pymongo error by its type alone (its text can name
    the cluster's hosts), anything else by its type and the start of its message."""
    if isinstance(error, KeyboardInterrupt):
        return "interrupted (Ctrl-C)"
    if isinstance(error, PyMongoError):
        return type(error).__name__
    message = str(error).strip().splitlines()[0][:200] if str(error).strip() else ""
    return f"{type(error).__name__}: {message}" if message else type(error).__name__


# --- Inputs -------------------------------------------------------------------------------------


def load_records(catalog: Catalog, data_dir: Path) -> list[ProductRecord]:
    """The catalog's records, built by the Catalogs seat's builders from the raw files."""
    if catalog == "project-2020":
        import pandas as pd

        from nackshop.catalogs.project import build_project_records

        return build_project_records(pd.read_parquet(data_dir / "raw/2020/0000.parquet"))
    import gzip
    import json

    import pandas as pd

    from nackshop.catalogs.extended import build_extended_records

    manifest = pd.read_csv("manifests/extended-2023.csv", dtype={"product_id": str})
    with gzip.open(data_dir / "raw/2023/extended-2023-raw.jsonl.gz", "rt", encoding="utf-8") as f:
        raw = [json.loads(line) for line in f if line.strip()]
    return build_extended_records(raw, manifest)


def load_colors(path: Path) -> list[ColorRecord]:
    """The committed color table (one JSON row per product)."""
    with path.open(encoding="utf-8") as handle:
        return [ColorRecord.model_validate_json(line) for line in handle if line.strip()]


def photo_reader(catalog: Catalog, data_dir: Path) -> Callable[[str], bytes | None]:
    """`image_for` for `build_index`: a product's cached main photo, or None when it has none."""

    def image_for(product_id: str) -> bytes | None:
        path = image_path(catalog, product_id, data_dir)
        return path.read_bytes() if path.is_file() else None

    return image_for


def estimate_tokens(text: str) -> int:
    """A deliberately high estimate of Voyage's token count for one document."""
    return math.ceil(len(text) / 4) + TOKEN_OVERHEAD


def photo_pixels(photo: bytes) -> int:
    """Width x height (what Voyage counts); only the header is read."""
    with Image.open(io.BytesIO(photo)) as image:
        width, height = image.size
    return width * height


# --- The embedding cache ------------------------------------------------------------------------


class EmbeddingCache:
    """Vectors on disk, keyed by model, dimension, input kind and the exact input. SQLite, one
    file per model and dimension; each `put` is committed, so nothing paid for is lost when a run
    stops. Kinds: `document` (document text), `image` (a photo, embedded as a document) and
    `query` (query text)."""

    def __init__(self, path: Path, *, model: str, dim: int, read_only: bool = False):
        self.path = path
        self.model = model
        self.dim = dim
        self.read_only = read_only
        if read_only:  # a dry run writes nothing: an existing cache read-only, else an empty one
            target = f"file:{path}?mode=ro" if path.is_file() else "file::memory:"
            self._db = sqlite3.connect(target, uri=True)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(path)
        if not (read_only and path.is_file()):
            self._db.execute(
                "CREATE TABLE IF NOT EXISTS vectors (key TEXT PRIMARY KEY, vector BLOB)"
            )
            self._db.commit()

    @classmethod
    def for_embedder(
        cls, data_dir: Path, model: str, dim: int, *, read_only: bool = False
    ) -> "EmbeddingCache":
        path = data_dir / CACHE_DIR / f"{model}-{dim}.sqlite"
        return cls(path, model=model, dim=dim, read_only=read_only)

    def key(self, kind: str, payload: str | bytes) -> str:
        data = payload.encode("utf-8") if isinstance(payload, str) else bytes(payload)
        digest = hashlib.sha256(f"{self.model}\0{self.dim}\0{kind}\0".encode())
        digest.update(data)
        return digest.hexdigest()

    def get_many(self, keys: Sequence[str]) -> dict[str, list[float]]:
        found: dict[str, list[float]] = {}
        unique = list(dict.fromkeys(keys))
        for start in range(0, len(unique), 500):
            part = unique[start : start + 500]
            marks = ",".join("?" * len(part))
            rows = self._db.execute(
                f"SELECT key, vector FROM vectors WHERE key IN ({marks})", part
            ).fetchall()
            for key, blob in rows:
                found[key] = np.frombuffer(blob, dtype=np.float32).astype(float).tolist()
        return found

    def put_many(self, items: Sequence[tuple[str, list[float]]]) -> None:
        for _, vector in items:
            if len(vector) != self.dim:
                raise ValueError(f"a {len(vector)}-dimension vector for a {self.dim} cache")
        self._db.executemany(
            "INSERT OR REPLACE INTO vectors (key, vector) VALUES (?, ?)",
            [(key, np.asarray(vector, dtype=np.float32).tobytes()) for key, vector in items],
        )
        self._db.commit()

    def __len__(self) -> int:
        return self._db.execute("SELECT COUNT(*) FROM vectors").fetchone()[0]

    def close(self) -> None:
        self._db.close()


@dataclass
class Progress:
    """What a build has embedded or read from the cache, for the log."""

    phase: str = "embed"
    total_texts: int = 0
    total_images: int = 0
    texts: int = 0
    images: int = 0
    cached_texts: int = 0
    cached_images: int = 0
    started: float = field(default_factory=time.monotonic)


class CachedEmbedder:
    """An `Embedder` over another one (`VoyageEmbedder`) and an `EmbeddingCache`: cached inputs
    are served from disk, the rest are embedded and cached at once. Before each call to the
    inner embedder it checks the run's usage cap (measured use so far plus a high estimate of
    the call) and raises `UsageCapReached` instead of crossing it. Logs progress."""

    def __init__(
        self,
        inner: Embedder,
        cache: EmbeddingCache,
        *,
        token_cap: int,
        pixel_cap: int,
        progress: Progress | None = None,
    ):
        if (inner.model, inner.dim) != (cache.model, cache.dim):
            raise ValueError("the cache is for another model or dimension than the embedder")
        self._inner = inner
        self._cache = cache
        self._token_cap = token_cap
        self._pixel_cap = pixel_cap
        self.progress = progress or Progress()
        self._estimated_tokens = 0
        self._estimated_pixels = 0

    @property
    def model(self) -> str:
        return self._inner.model

    @property
    def dim(self) -> int:
        return self._inner.dim

    def usage(self) -> dict[str, int]:
        """The inner embedder's measured use (its estimate when it reports none)."""
        measured = getattr(self._inner, "usage", None)
        if callable(measured):
            return dict(measured())
        return {"text_tokens": self._estimated_tokens, "image_pixels": self._estimated_pixels}

    def _check_cap(self, tokens: int, pixels: int) -> None:
        used = self.usage()
        if used.get("text_tokens", 0) + tokens > self._token_cap:
            raise UsageCapReached(
                f"the next call (about {tokens:,} text tokens) would pass this run's cap of "
                f"{self._token_cap:,} tokens; {used.get('text_tokens', 0):,} used so far"
            )
        if used.get("image_pixels", 0) + pixels > self._pixel_cap:
            raise UsageCapReached(
                f"the next call (about {pixels:,} pixels) would pass this run's cap of "
                f"{self._pixel_cap:,} pixels; {used.get('image_pixels', 0):,} used so far"
            )

    def _through_cache(
        self,
        kind: str,
        inputs: Sequence[str | bytes],
        embed: Callable[[list[Any]], list[list[float]]],
        cost: Callable[[Any], tuple[int, int]],
    ) -> tuple[list[list[float]], int]:
        keys = [self._cache.key(kind, item) for item in inputs]
        found = self._cache.get_many(keys)
        missing: dict[str, str | bytes] = {}
        for key, item in zip(keys, inputs, strict=True):
            if key not in found:
                missing.setdefault(key, item)
        if missing:
            tokens = pixels = 0
            for item in missing.values():
                t, p = cost(item)
                tokens, pixels = tokens + t, pixels + p
            self._check_cap(tokens, pixels)
            vectors = embed(list(missing.values()))
            if len(vectors) != len(missing):
                raise ValueError(f"{len(vectors)} vectors for {len(missing)} inputs")
            self._estimated_tokens += tokens
            self._estimated_pixels += pixels
            # As stored (float32), so a vector is the same whether it was just embedded or cached
            stored = [np.asarray(v, dtype=np.float32).astype(float).tolist() for v in vectors]
            fresh = list(zip(missing, stored, strict=True))
            self._cache.put_many(fresh)
            found.update(fresh)
        return [found[key] for key in keys], len(inputs) - sum(1 for key in keys if key in missing)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        vectors, cached = self._through_cache(
            "document", texts, self._inner.embed_documents, lambda t: (estimate_tokens(t), 0)
        )
        self.progress.texts += len(texts)
        self.progress.cached_texts += cached
        self._log()
        return vectors

    def embed_images(self, images: list[bytes]) -> list[list[float]]:
        vectors, cached = self._through_cache(
            "image", images, self._inner.embed_images, lambda p: (0, photo_pixels(p))
        )
        self.progress.images += len(images)
        self.progress.cached_images += cached
        if self.progress.phase == "embed":
            self._log()
        return vectors

    def embed_query(self, text: str) -> list[float]:
        vectors, _ = self._through_cache(
            "query",
            [text],
            lambda texts: [self._inner.embed_query(texts[0])],
            lambda t: (estimate_tokens(t), 0),
        )
        return vectors[0]

    def _log(self) -> None:
        p = self.progress
        used = self.usage()
        log.info(
            "[%5.0f s] %s: documents %s/%s (cached %s), photos %s/%s (cached %s); Voyage so far: "
            "%s text tokens, %s pixels",
            time.monotonic() - p.started,
            p.phase,
            f"{p.texts:,}",
            f"{p.total_texts:,}",
            f"{p.cached_texts:,}",
            f"{p.images:,}",
            f"{p.total_images:,}",
            f"{p.cached_images:,}",
            f"{used.get('text_tokens', 0):,}",
            f"{used.get('image_pixels', 0):,}",
        )
        if p.phase == "write" and p.total_texts and p.texts >= p.total_texts:
            log.info("writing the last batch, then building the search indexes (minutes)")


# --- The plan -----------------------------------------------------------------------------------


@dataclass
class Plan:
    """What a build would do, computed before anything is embedded or written."""

    catalog: Catalog
    database: str
    dim: int
    fields: tuple[DocField, ...]
    products: int
    with_photo: int
    color_rows: int
    texts_to_embed: int  # distinct documents not in the cache
    photos_to_embed: int  # distinct photos not in the cache
    texts_cached: int  # distinct documents already in the cache
    photos_cached: int
    projected_tokens: int
    projected_pixels: int
    products_bytes: int
    vectors_bytes: int
    index_bytes: int  # the `_id` indexes, estimated (`INDEX_BYTES_PER_DOC`)
    token_cap: int
    pixel_cap: int

    @property
    def stored_mb(self) -> float:
        return (self.products_bytes + self.vectors_bytes + self.index_bytes) / 1e6

    @property
    def staged(self) -> bool:
        """Whether the new catalog can be written beside the live one: two copies fit."""
        return 2 * self.stored_mb <= STORAGE_BUDGET_MB

    def problems(self) -> list[str]:
        """Why this build must not run (empty when it may)."""
        found: list[str] = []
        if self.projected_tokens > self.token_cap:
            found.append(
                f"projected Voyage use of {self.projected_tokens:,} text tokens is over this "
                f"run's cap of {self.token_cap:,} ({USAGE_CAP:.0%} of the free "
                f"{FREE_TEXT_TOKENS:,})"
            )
        if self.projected_pixels > self.pixel_cap:
            found.append(
                f"projected Voyage use of {self.projected_pixels:,} pixels is over this run's "
                f"cap of {self.pixel_cap:,} ({USAGE_CAP:.0%} of the free {FREE_PIXELS:,})"
            )
        if self.stored_mb > STORAGE_BUDGET_MB:
            found.append(
                f"the stored data would be about {self.stored_mb:.0f} MB (products "
                f"{self.products_bytes / 1e6:.0f} MB, vectors {self.vectors_bytes / 1e6:.0f} MB "
                f"at {self.dim} dimensions, `_id` indexes {self.index_bytes / 1e6:.0f} MB), over "
                f"the {STORAGE_BUDGET_MB:.0f} MB budget per cluster (ARCHITECTURE.md Section 6). "
                "The layout is `nackshop.retrieval.schema`'s; this check measures it, so it lifts "
                "once the layout fits"
            )
        return found

    def lines(self) -> list[str]:
        fraction_t = self.projected_tokens / FREE_TEXT_TOKENS
        fraction_p = self.projected_pixels / FREE_PIXELS
        write = (
            "staged beside the live catalog, then a swap (two copies fit)"
            if self.staged
            else "in place (two copies don't fit): search is down for the whole write"
        )
        return [
            f"{self.catalog} -> database {self.database}",
            f"  model {MODEL}, {self.dim} dimensions, document fields: {', '.join(self.fields)}",
            f"  products {self.products:,}; with a photo {self.with_photo:,}; without "
            f"{self.products - self.with_photo:,}; color rows {self.color_rows:,}",
            f"  to embed: {self.texts_to_embed:,} documents and {self.photos_to_embed:,} photos "
            f"(distinct; already cached: {self.texts_cached:,} and {self.photos_cached:,})",
            f"  projected Voyage use: about {self.projected_tokens:,} text tokens "
            f"({fraction_t:.2%} of the free allowance) and {self.projected_pixels:,} pixels "
            f"({fraction_p:.2%}); cap {USAGE_CAP:.0%} of each, per run",
            "  Voyage use already on this account: not tracked here; see Voyage's dashboard",
            f"  stored data: about {self.stored_mb:.1f} MB (products "
            f"{self.products_bytes / 1e6:.1f}, vectors {self.vectors_bytes / 1e6:.1f}, `_id` "
            f"indexes about {self.index_bytes / 1e6:.1f}) of the {STORAGE_BUDGET_MB:.0f} MB "
            "budget; search indexes and other databases on the cluster not counted",
            f"  write: {write}",
        ]


def make_plan(
    target: Target,
    records: list[ProductRecord],
    colors: list[ColorRecord],
    image_for: Callable[[str], bytes | None],
    cache: EmbeddingCache,
    *,
    dim: int,
    fields: tuple[DocField, ...] = DEFAULT_FIELDS,
    usage_cap: float = USAGE_CAP,
) -> Plan:
    """Counts, cache hits, projected Voyage use and projected storage for a build. Storage is the
    BSON size of exactly what `build_index` writes (`schema.product_document`,
    `schema.vector_document`), plus `INDEX_BYTES_PER_DOC` per document."""
    color_of = {color.product_id: color for color in colors}
    zero = [0.0] * dim
    products_bytes = vectors_bytes = documents = 0
    texts: dict[str, int] = {}  # cache key -> estimated tokens, for documents not cached
    photos: dict[str, int] = {}  # cache key -> pixels, for photos not cached
    text_keys: list[tuple[str, int]] = []
    photo_keys: list[tuple[str, bytes]] = []
    with_photo = 0
    for record in records:
        color = color_of.get(record.id)
        document = render_document(record, color, fields)
        products_bytes += len(bson.encode(product_document(record, color)))
        vectors_bytes += len(bson.encode(vector_document(record, color, "text", zero)))
        documents += 2
        text_keys.append((cache.key("document", document), estimate_tokens(document)))
        photo = image_for(record.id)
        if photo:
            with_photo += 1
            vectors_bytes += len(bson.encode(vector_document(record, color, "image", zero)))
            documents += 1
            photo_keys.append((cache.key("image", photo), photo))
    cached = cache.get_many([k for k, _ in text_keys] + [k for k, _ in photo_keys])
    for key, tokens in text_keys:
        if key not in cached:
            texts[key] = tokens
    for key, photo in photo_keys:
        if key not in cached and key not in photos:
            photos[key] = photo_pixels(photo)
    text_hits = {key for key, _ in text_keys if key in cached}
    photo_hits = {key for key, _ in photo_keys if key in cached}
    return Plan(
        catalog=target.catalog,
        database=target.database,
        dim=dim,
        fields=tuple(fields),
        products=len(records),
        with_photo=with_photo,
        color_rows=sum(1 for record in records if record.id in color_of),
        texts_to_embed=len(texts),
        photos_to_embed=len(photos),
        texts_cached=len(text_hits),
        photos_cached=len(photo_hits),
        projected_tokens=sum(texts.values()),
        projected_pixels=sum(photos.values()),
        products_bytes=products_bytes,
        vectors_bytes=vectors_bytes,
        index_bytes=documents * INDEX_BYTES_PER_DOC,
        token_cap=int(FREE_TEXT_TOKENS * usage_cap),
        pixel_cap=int(FREE_PIXELS * usage_cap),
    )


# --- Phase 1: embed -----------------------------------------------------------------------------

TEXT_BATCH = 128  # documents per embedder call while warming the cache (as build_index)
PHOTO_BATCH = 32  # photos per embedder call while warming the cache (as build_index)


def warm_cache(
    records: list[ProductRecord],
    colors: list[ColorRecord],
    image_for: Callable[[str], bytes | None],
    embedder: CachedEmbedder,
    *,
    fields: tuple[DocField, ...] = DEFAULT_FIELDS,
) -> None:
    """Phase 1: embed every document and photo the build needs into the cache, touching no
    database. Raises `UsageCapReached` before a call that would pass the cap."""
    color_of = {color.product_id: color for color in colors}
    progress = embedder.progress
    progress.phase = "embed"
    progress.total_texts = len(records)
    progress.total_images = sum(1 for record in records if image_for(record.id))
    for start in range(0, len(records), TEXT_BATCH):
        batch = records[start : start + TEXT_BATCH]
        embedder.embed_documents(
            [render_document(record, color_of.get(record.id), fields) for record in batch]
        )
        photos = [photo for record in batch if (photo := image_for(record.id))]
        for first in range(0, len(photos), PHOTO_BATCH):
            embedder.embed_images(photos[first : first + PHOTO_BATCH])


# --- Phase 2: write -----------------------------------------------------------------------------

POLL_S = 2.0  # between checks on Atlas's search indexes


class _CollectionView:
    """A catalog collection as `build_index` sees it: writes go to `real`, and search indexes are
    recorded instead of created, so the runner creates them when it chooses (`build_index`'s own
    wait then finds them ready)."""

    def __init__(self, real: Any, name: str, recorded: list[tuple[str, SearchIndexModel]]):
        self._real, self._name, self._recorded = real, name, recorded

    def create_search_index(self, model: SearchIndexModel) -> str:
        self._recorded.append((self._name, model))
        return model.document["name"]

    def list_search_indexes(self, name: str | None = None) -> list[dict[str, Any]]:
        return [
            {"name": model.document["name"], "queryable": True, "status": "READY"}
            for collection, model in self._recorded
            if collection == self._name and name in (None, model.document["name"])
        ]

    def __getattr__(self, attribute: str) -> Any:
        return getattr(self._real, attribute)


class _WriteTarget:
    """The catalog database as `build_index` sees it: `products` and `vectors` are written to
    `<name><suffix>`, and their search indexes go to `recorded` instead of Atlas."""

    def __init__(self, db: Database, suffix: str):
        self._db, self._suffix = db, suffix
        self.recorded: list[tuple[str, SearchIndexModel]] = []

    def _real_name(self, name: str) -> str:
        return name + self._suffix if name in (PRODUCTS, VECTORS) else name

    def __getitem__(self, name: str) -> Any:
        real = self._db[self._real_name(name)]
        return _CollectionView(real, name, self.recorded) if name in (PRODUCTS, VECTORS) else real

    def drop_collection(self, name: str) -> None:
        self._db.drop_collection(self._real_name(name))

    def __getattr__(self, attribute: str) -> Any:
        return getattr(self._db, attribute)


def _search_indexes(db: Database, name: str) -> list[dict[str, Any]]:
    if name not in set(db.list_collection_names()):
        return []
    return list(db[name].list_search_indexes())


def search_index_models(db: Database) -> list[tuple[str, SearchIndexModel]]:
    """The catalog's current search indexes, as models that recreate them exactly."""
    models: list[tuple[str, SearchIndexModel]] = []
    for name in (PRODUCTS, VECTORS):
        for index in _search_indexes(db, name):
            definition = index.get("latestDefinition") or index.get("definition") or {}
            kind = index.get("type") or ("vectorSearch" if "fields" in definition else "search")
            models.append((name, SearchIndexModel(definition, name=index["name"], type=kind)))
    return models


def drop_search_indexes(db: Database, timeout_s: float = INDEX_DROP_TIMEOUT_S) -> None:
    """Drop the catalog's search indexes and wait until Atlas has removed them."""
    for name in (PRODUCTS, VECTORS):
        for index in _search_indexes(db, name):
            db[name].drop_search_index(index["name"])
    deadline = time.monotonic() + timeout_s
    for name in (PRODUCTS, VECTORS):
        while _search_indexes(db, name):
            if time.monotonic() > deadline:
                raise TimeoutError(f"the search indexes of {name!r} were not removed in time")
            time.sleep(POLL_S)


def ensure_search_indexes(
    db: Database,
    models: Sequence[tuple[str, SearchIndexModel]],
    timeout_s: float = SEARCH_INDEX_TIMEOUT_S,
    *,
    wait: bool = True,
) -> None:
    """Create whichever of `models` the catalog lacks, then (with `wait`) wait until every one of
    them is queryable."""
    for name, model in models:
        present = {index["name"] for index in _search_indexes(db, name)}
        if model.document["name"] not in present:
            db[name].create_search_index(model)
    if not wait:
        return
    deadline = time.monotonic() + timeout_s
    for name, model in models:
        wanted = model.document["name"]
        while True:
            index = next((i for i in _search_indexes(db, name) if i["name"] == wanted), None)
            if index is not None and index.get("queryable"):
                break
            if index is not None and index.get("status") == "FAILED":
                raise RuntimeError(f"search index {wanted!r} failed: {index.get('message')}")
            if time.monotonic() > deadline:
                raise TimeoutError(f"search index {wanted!r} was not queryable in time")
            time.sleep(POLL_S)


def _rename_staged(db: Database, name: str) -> None:
    db[name + STAGING_SUFFIX].rename(name, dropTarget=True)


def _restore_old(
    db: Database,
    old: Sequence[tuple[str, SearchIndexModel]],
    error: BaseException,
    timeout_s: float,
) -> BuildFailed:
    """After a failure before any old data was dropped: put the old search indexes back."""
    interrupted = isinstance(error, KeyboardInterrupt)
    try:
        ensure_search_indexes(db, old, timeout_s, wait=not interrupted)
    except BaseException:  # noqa: BLE001 - reported below, with the first error
        return BuildFailed(
            f"Stopped before any data changed, but restoring the old search indexes failed: "
            f"{db.name} holds the old catalog with no search index, so it is unsearchable.",
            error,
        )
    restored = "requested again (searchable in minutes)" if interrupted else "restored"
    return BuildFailed(
        f"Stopped before any data changed. {db.name} still holds the old catalog and its search "
        f"indexes were {restored}, so it serves as before.",
        error,
    )


def _finish_new(
    db: Database,
    new: Sequence[tuple[str, SearchIndexModel]],
    error: BaseException,
    timeout_s: float,
    renames: Sequence[str] = (),
) -> BuildFailed | None:
    """After a failure once the new data is in place: finish the renames still due and the search
    indexes. None when that worked (the build is complete)."""
    interrupted = isinstance(error, KeyboardInterrupt)
    try:
        for name in renames:
            _rename_staged(db, name)
        ensure_search_indexes(db, new, timeout_s, wait=not interrupted)
    except BaseException:  # noqa: BLE001 - reported below, with the first error
        return BuildFailed(
            f"{db.name} holds the new catalog, but finishing it failed, so it has no search "
            "index and is unsearchable. (The free tier allows 3 search indexes per cluster: if "
            "the error is about that, remove leftover ones first.)",
            error,
        )
    if interrupted:
        return BuildFailed(
            f"Interrupted near the end. {db.name} holds the new catalog and its search indexes "
            "were requested: it becomes searchable in minutes.",
            error,
        )
    log.warning(
        "the write hit an error (%s) but was finished: %s holds the new catalog",
        error_text(error),
        db.name,
    )
    return None


def _write_staged(
    records: list[ProductRecord],
    colors: list[ColorRecord],
    image_for: Callable[[str], bytes | None],
    embedder: Embedder,
    db: Database,
    *,
    catalog: Catalog,
    render: Callable[[ProductRecord, ColorRecord | None], str],
    drop_timeout_s: float,
    index_timeout_s: float,
) -> IndexStats:
    """Write beside the live catalog, then swap (see the module docstring)."""
    view = _WriteTarget(db, STAGING_SUFFIX)
    log.info("writing the new catalog beside the live one; %s keeps serving meanwhile", db.name)
    try:
        stats = build_index(
            records, colors, image_for, embedder, view, catalog=catalog, render=render
        )
    except BaseException as error:
        for name in (PRODUCTS, VECTORS):
            try:
                db.drop_collection(name + STAGING_SUFFIX)
            except BaseException:  # noqa: BLE001 - leftovers are dropped by the next run anyway
                pass
        raise BuildFailed(
            f"Stopped while writing the new catalog beside the live one. {db.name} was not "
            "changed: the old catalog still serves.",
            error,
        ) from error
    old = search_index_models(db)
    log.warning(
        "swapping in the new catalog: %s has no search until its new search indexes are ready "
        "(usually minutes)",
        db.name,
    )
    moved: list[str] = []
    try:
        drop_search_indexes(db, drop_timeout_s)
        for name in (VECTORS, PRODUCTS):
            _rename_staged(db, name)
            moved.append(name)
        db.drop_collection(BUILD_INFO)
        ensure_search_indexes(db, view.recorded, index_timeout_s)
    except BaseException as error:
        if not moved:
            raise _restore_old(db, old, error, index_timeout_s) from error
        due = [name for name in (VECTORS, PRODUCTS) if name not in moved]
        failure = _finish_new(db, view.recorded, error, index_timeout_s, due)
        if failure is not None:
            raise failure from error
    return stats


def _write_in_place(
    records: list[ProductRecord],
    colors: list[ColorRecord],
    image_for: Callable[[str], bytes | None],
    embedder: Embedder,
    db: Database,
    *,
    catalog: Catalog,
    render: Callable[[ProductRecord, ColorRecord | None], str],
    drop_timeout_s: float,
    index_timeout_s: float,
) -> IndexStats:
    """Drop the old catalog, write the new one, create its search indexes."""
    view = _WriteTarget(db, "")
    old = search_index_models(db)
    log.warning(
        "rewriting %s in place (two copies don't fit the storage budget): it has no search from "
        "now until the new search indexes are ready",
        db.name,
    )
    dropped = False
    try:
        drop_search_indexes(db, drop_timeout_s)
        for name in (PRODUCTS, VECTORS, BUILD_INFO):
            db.drop_collection(name)
        dropped = True
        stats = build_index(
            records, colors, image_for, embedder, view, catalog=catalog, render=render
        )
    except BaseException as error:
        if not dropped:
            raise _restore_old(db, old, error, index_timeout_s) from error
        raise BuildFailed(
            f"Stopped while rewriting {db.name} in place: it holds part of the new catalog and no "
            "search index, so it is unsearchable.",
            error,
        ) from error
    try:
        ensure_search_indexes(db, view.recorded, index_timeout_s)
    except BaseException as error:
        failure = _finish_new(db, view.recorded, error, index_timeout_s)
        if failure is not None:
            raise failure from error
    return stats


def run_build(
    target: Target,
    records: list[ProductRecord],
    colors: list[ColorRecord],
    image_for: Callable[[str], bytes | None],
    embedder: CachedEmbedder,
    db: Database,
    *,
    fields: tuple[DocField, ...] = DEFAULT_FIELDS,
    staged: bool = True,
    index_drop_timeout_s: float = INDEX_DROP_TIMEOUT_S,
    search_index_timeout_s: float = SEARCH_INDEX_TIMEOUT_S,
) -> IndexStats:
    """Phase 1, `warm_cache` (Voyage; no database), then phase 2, staged or in place, then
    `build_info`. Raises `BuildFailed`, saying what the database holds, when either phase stops.
    The caller has checked the plan."""
    started = time.monotonic()
    try:
        warm_cache(records, colors, image_for, embedder, fields=fields)
    except BaseException as error:
        raise BuildFailed(
            f"Stopped while embedding. {db.name} was not touched; the vectors embedded so far are "
            "in the local cache.",
            error,
        ) from error
    progress = embedder.progress
    embedder.progress = Progress(
        phase="write", total_texts=progress.total_texts, total_images=progress.total_images
    )
    log.info("every vector is cached; writing %s", db.name)

    def render(record: ProductRecord, color: ColorRecord | None) -> str:
        return render_document(record, color, fields)

    write = _write_staged if staged else _write_in_place
    stats = write(
        records,
        colors,
        image_for,
        embedder,
        db,
        catalog=target.catalog,
        render=render,
        drop_timeout_s=index_drop_timeout_s,
        index_timeout_s=search_index_timeout_s,
    )
    usage = embedder.usage()
    try:
        db[BUILD_INFO].replace_one(
            {"_id": "current"},
            {
                "catalog": target.catalog,
                "model": embedder.model,
                "dim": stats.dim,
                "quantization": "int8 (schema.quantize)",
                "fields": list(fields),
                "products": stats.products,
                "vectors": stats.vectors,
                "missing_images": stats.missing_images,
                "write": "staged" if staged else "in place",
                "built_at": datetime.now(UTC),
                "seconds": round(time.monotonic() - started),
                "voyage_text_tokens": usage.get("text_tokens", 0),
                "voyage_image_pixels": usage.get("image_pixels", 0),
            },
            upsert=True,
        )
    except PyMongoError as error:
        log.warning("the catalog is built, but recording build_info failed (%s)", error_text(error))
    return stats


# --- The command --------------------------------------------------------------------------------


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m nackshop.retrieval.build",
        description="Build a catalog's search index from the real records (Voyage, then Atlas).",
    )
    ap.add_argument("--catalog", required=True, choices=list(TARGETS))
    ap.add_argument("--dim", type=int, default=DEFAULT_DIM, choices=DIMENSIONS)
    ap.add_argument(
        "--dry-run", action="store_true", help="embed nothing, connect to nothing: the plan only"
    )
    ap.add_argument(
        "--limit", type=int, help="only the first N records; allowed only with --dry-run"
    )
    ap.add_argument(
        "--yes", action="store_true", help="really replace the catalog's database (not a dry run)"
    )
    return ap


def resume_command(catalog: Catalog, dim: int) -> str:
    """The command that repeats a build; after a failure it finishes from the cache."""
    return f"make index CATALOG={catalog} DIM={dim} YES=1"


def main(argv: Sequence[str] | None = None, *, settings: Settings | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.limit is not None and args.limit < 1:
        print("--limit must be at least 1", file=sys.stderr)
        return 2
    if args.limit is not None and not args.dry_run:
        print(
            "--limit builds only part of the catalog, so it is allowed only with --dry-run: a "
            "trial must never replace the live catalog.",
            file=sys.stderr,
        )
        return 2
    logging.basicConfig(
        level=logging.WARNING, format="%(asctime)s %(message)s", datefmt="%H:%M:%S", force=True
    )
    logging.getLogger("nackshop").setLevel(logging.INFO)
    settings = settings or get_settings()
    target = TARGETS[args.catalog]
    data_dir = settings.data_dir

    print(f"Building the {args.catalog} records ...", flush=True)
    records = load_records(target.catalog, data_dir)
    if args.limit:
        records = records[: args.limit]
    colors = load_colors(target.colors)
    image_for = photo_reader(target.catalog, data_dir)
    cache = EmbeddingCache.for_embedder(data_dir, MODEL, args.dim, read_only=args.dry_run)
    try:
        plan = make_plan(target, records, colors, image_for, cache, dim=args.dim)
        uri = getattr(settings, target.uri_setting)
        print("Plan:", *plan.lines(), sep="\n")
        print(
            f"  {target.uri_setting.upper()}: {'set' if uri else 'NOT SET'}; VOYAGE_API_KEY: "
            f"{'set' if settings.voyage_api_key else 'NOT SET'}; cache {cache.path}"
        )
        problems = plan.problems()
        for problem in problems:
            print(f"REFUSED: {problem}.", file=sys.stderr)
        if args.dry_run:
            print("Dry run: nothing was embedded or written.")
            return 1 if problems else 0
        if problems:
            return 1
        if not args.yes:
            print(
                f"Not built: this replaces {target.database}, which the live API reads. "
                "Add --yes (make index ... YES=1) to build.",
                file=sys.stderr,
            )
            return 1
        if uri is None:
            print(f"Not built: {target.uri_setting.upper()} is not set.", file=sys.stderr)
            return 1
        if settings.voyage_api_key is None and plan.texts_to_embed + plan.photos_to_embed:
            print("Not built: VOYAGE_API_KEY is not set.", file=sys.stderr)
            return 1
        return _build(target, records, colors, image_for, cache, plan, settings, args.dim)
    finally:
        cache.close()


def _build(
    target: Target,
    records: list[ProductRecord],
    colors: list[ColorRecord],
    image_for: Callable[[str], bytes | None],
    cache: EmbeddingCache,
    plan: Plan,
    settings: Settings,
    dim: int,
) -> int:
    from pymongo import MongoClient

    from nackshop.retrieval.embedder import VoyageEmbedder

    key = settings.voyage_api_key
    voyage = VoyageEmbedder(key.get_secret_value(), dim=dim) if key else _NoVoyage(MODEL, dim)
    embedder = CachedEmbedder(voyage, cache, token_cap=plan.token_cap, pixel_cap=plan.pixel_cap)
    uri = getattr(settings, target.uri_setting)
    command = resume_command(target.catalog, dim)
    try:
        client: MongoClient = MongoClient(uri.get_secret_value(), timeoutMS=60_000)
    except PyMongoError as error:
        print(
            f"Not built: {target.uri_setting.upper()} is not usable ({error_text(error)}).",
            file=sys.stderr,
        )
        return 1
    try:
        stats = run_build(
            target,
            records,
            colors,
            image_for,
            embedder,
            client[target.database],
            staged=plan.staged,
        )
    except BuildFailed as failure:
        print(f"FAILED ({failure.cause}). {failure.state}", file=sys.stderr)
        print(f"To finish, run: {command}", file=sys.stderr)
        print(
            "It reads every vector already embedded from the local cache (after a failure while "
            "writing, that is all of them), so nothing is embedded twice.",
            file=sys.stderr,
        )
        return 130 if failure.interrupted else 1
    finally:
        client.close()
    usage = embedder.usage()
    print(
        f"Built {stats.catalog} into {target.database}: {stats.products:,} products, "
        f"{stats.vectors:,} vectors at {stats.dim} dimensions, {stats.missing_images:,} without "
        f"a photo. Voyage this run: {usage.get('text_tokens', 0):,} text tokens, "
        f"{usage.get('image_pixels', 0):,} pixels ({usage.get('requests', 0):,} requests, "
        f"{usage.get('retries', 0):,} retries)."
    )
    return 0


class _NoVoyage:
    """Stands in for Voyage when every vector is cached and no key is set: any call is a bug."""

    def __init__(self, model: str, dim: int):
        self.model, self.dim = model, dim

    def _fail(self, *_: Any) -> Any:
        raise RuntimeError("a vector was missing from the cache and VOYAGE_API_KEY is not set")

    embed_documents = embed_images = embed_query = _fail


if __name__ == "__main__":
    sys.exit(main())

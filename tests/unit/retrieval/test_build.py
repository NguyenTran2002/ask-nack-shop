"""Unit tests for the index build runner (`nackshop.retrieval.build`): fakes only, no Voyage, no
Atlas, no network. The database is an in-memory fake that records what `build_index` and the
runner do to it, in order, and can be told to fail a given operation."""

import io
import subprocess
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import bson
import numpy as np
import pytest
from PIL import Image
from pymongo.errors import AutoReconnect

from nackshop.catalogs.document import DEFAULT_FIELDS, render_document
from nackshop.config import Settings
from nackshop.contracts.ids import image_path
from nackshop.retrieval import build
from nackshop.retrieval.build import (
    BUILD_INFO,
    INDEX_BYTES_PER_DOC,
    STAGING_SUFFIX,
    TARGETS,
    BuildFailed,
    CachedEmbedder,
    EmbeddingCache,
    Progress,
    UsageCapReached,
    make_plan,
    run_build,
    warm_cache,
)
from nackshop.retrieval.index import build_index
from nackshop.retrieval.schema import KEYWORD_INDEX, PRODUCTS, VECTOR_INDEX, VECTORS
from nackshop.testing import FakeEmbedder, fixture_colors, fixture_image, fixture_records

REPO = Path(__file__).resolve().parents[3]
FIXTURES = REPO / "fixtures"
TARGET = TARGETS["project-2020"]
RECORDS = fixture_records("project-2020")
COLORS = [c for c in fixture_colors() if c.product_id in {r.id for r in RECORDS}]
NO_PHOTO = {RECORDS[0].id, RECORDS[1].id}  # built as if their photo were missing
BIG = 10**15
HOST = "cluster-a.example.mongodb.net"  # appears only inside the fake's errors


def image_for(product_id: str) -> bytes | None:
    if product_id in NO_PHOTO:
        return None
    path = image_path("project-2020", product_id, FIXTURES)
    return path.read_bytes() if path.is_file() else None


class FakeCollection:
    def __init__(self, db: "FakeDatabase", name: str):
        self.db, self.name = db, name
        self.docs: dict[str, dict] = {}
        self.search_indexes: dict[str, dict] = {}

    def insert_many(self, docs, ordered=True):
        self.db.record("insert", self.name, len(docs))
        for doc in docs:
            self.docs[doc["_id"]] = doc

    def replace_one(self, query, doc, upsert=False):
        self.db.record("replace", self.name)
        self.docs[query["_id"]] = {"_id": query["_id"], **doc}

    def rename(self, new_name, dropTarget=False):
        self.db.record("rename", self.name, new_name)
        if new_name in self.db.collections and not dropTarget:
            raise RuntimeError(f"{new_name} exists")
        self.db.collections.pop(self.name)
        self.db.collections[new_name] = self
        self.name = new_name

    def create_search_index(self, model):
        document = model.document
        if document["name"] in self.search_indexes:
            raise RuntimeError(f"duplicate search index {document['name']}")
        self.db.record("create_search_index", self.name, document["name"])
        self.search_indexes[document["name"]] = {
            "name": document["name"],
            "type": document["type"],
            "queryable": True,
            "latestDefinition": document["definition"],
        }

    def list_search_indexes(self, name=None):
        indexes = list(self.search_indexes.values())
        return [i for i in indexes if name is None or i["name"] == name]

    def drop_search_index(self, name):
        self.db.record("drop_search_index", self.name, name)
        del self.search_indexes[name]


class FakeDatabase:
    name = "fake_catalog"

    def __init__(self):
        self.collections: dict[str, FakeCollection] = {}
        self.events: list[tuple] = []
        # (operation, collection) -> the call numbers (1-based) that fail, like a lost connection
        self.faults: dict[tuple[str, str], set[int]] = {}
        self._calls: Counter = Counter()

    def record(self, operation: str, collection: str, *detail) -> None:
        key = (operation, collection)
        self._calls[key] += 1
        if self._calls[key] in self.faults.get(key, set()):
            raise AutoReconnect(f"{HOST}:27017: connection closed during {operation}")
        self.events.append((operation, collection, *detail))

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections.setdefault(name, FakeCollection(self, name))

    def list_collection_names(self):
        return list(self.collections)

    def drop_collection(self, name):
        self.record("drop_collection", name)
        self.collections.pop(name, None)


class MeteredFake(FakeEmbedder):
    """FakeEmbedder with Voyage-like usage counters (tokens: characters / 4; pixels: w x h) and a
    log of its calls next to the database's events."""

    model = "voyage-multimodal-3.5"

    def __init__(self, dim=8, events=None):
        super().__init__(dim)
        self.text_tokens = self.image_pixels = 0
        self.events = events if events is not None else []

    def embed_documents(self, texts):
        self.events.append(("embed_documents", len(texts)))
        self.text_tokens += sum(len(t) // 4 for t in texts)
        return super().embed_documents(texts)

    def embed_images(self, images):
        self.events.append(("embed_images", len(images)))
        self.image_pixels += sum(build.photo_pixels(p) for p in images)
        return super().embed_images(images)

    def usage(self):
        return {"text_tokens": self.text_tokens, "image_pixels": self.image_pixels}


def cache_at(tmp_path: Path, model="voyage-multimodal-3.5", dim=8) -> EmbeddingCache:
    return EmbeddingCache(tmp_path / "cache.sqlite", model=model, dim=dim)


def cached(inner, cache, token_cap=BIG, pixel_cap=BIG) -> CachedEmbedder:
    return CachedEmbedder(inner, cache, token_cap=token_cap, pixel_cap=pixel_cap)


def live_catalog(tmp_path: Path) -> FakeDatabase:
    """A database already holding a built catalog (the first 10 records), as before a rebuild."""
    db = FakeDatabase()
    run_build(
        TARGET, RECORDS[:10], COLORS, image_for, cached(MeteredFake(), cache_at(tmp_path)), db
    )
    db.events.clear()
    db._calls.clear()  # fault numbers count from the rebuild
    return db


def is_live_old_catalog(db: FakeDatabase) -> bool:
    return (
        set(db[PRODUCTS].docs) == {r.id for r in RECORDS[:10]}
        and set(db[PRODUCTS].search_indexes) == {KEYWORD_INDEX}
        and set(db[VECTORS].search_indexes) == {VECTOR_INDEX}
    )


def is_live_new_catalog(db: FakeDatabase) -> bool:
    return (
        set(db[PRODUCTS].docs) == {r.id for r in RECORDS}
        and set(db[PRODUCTS].search_indexes) == {KEYWORD_INDEX}
        and set(db[VECTORS].search_indexes) == {VECTOR_INDEX}
    )


@pytest.fixture(autouse=True)
def no_waiting(monkeypatch):
    monkeypatch.setattr(build, "POLL_S", 0.0)


# --- the cache ----------------------------------------------------------------------------------


def test_the_cache_keeps_vectors_across_instances_and_keys_by_model_dim_and_kind(tmp_path):
    cache = cache_at(tmp_path)
    key = cache.key("document", "a red ball")
    cache.put_many([(key, [0.5] * 8)])
    cache.close()

    again = cache_at(tmp_path)
    assert again.get_many([key]) == {key: [0.5] * 8}
    assert len(again) == 1
    assert key != again.key("query", "a red ball")
    assert key != cache_at(tmp_path / "other", dim=16).key("document", "a red ball")
    assert key != cache_at(tmp_path / "m", model="other").key("document", "a red ball")
    with pytest.raises(ValueError, match="4-dimension vector for a 8 cache"):
        again.put_many([("k", [1.0] * 4)])


def test_a_read_only_cache_writes_no_file(tmp_path):
    path = tmp_path / "embeddings" / "cache.sqlite"
    cache = EmbeddingCache(path, model="m", dim=8, read_only=True)
    assert cache.get_many(["anything"]) == {}
    cache.close()
    assert not path.parent.exists()


def test_the_cached_embedder_embeds_each_distinct_input_once(tmp_path):
    inner = MeteredFake()
    embedder = cached(inner, cache_at(tmp_path))

    first = embedder.embed_documents(["a", "b", "a"])
    assert inner.texts_embedded == 2  # "a" once
    expected = FakeEmbedder(8).embed_documents(["a", "b", "a"])
    assert np.allclose(first, expected, atol=1e-7)

    second = embedder.embed_documents(["b", "a"])
    assert inner.texts_embedded == 2  # all from the cache
    assert second == [first[1], first[0]]
    assert embedder.progress.cached_texts == 2


def test_vectors_paid_for_before_a_crash_are_kept(tmp_path):
    class Flaky(MeteredFake):
        def embed_images(self, images):
            raise ConnectionError("dropped")

    photos = [fixture_image("project-2020", r.id) for r in RECORDS[2:4]]
    embedder = cached(Flaky(), cache_at(tmp_path))
    embedder.embed_documents(["kept"])
    with pytest.raises(ConnectionError):
        embedder.embed_images(photos)

    inner = MeteredFake()
    retry = cached(inner, cache_at(tmp_path))
    retry.embed_documents(["kept"])
    retry.embed_images(photos)
    assert (inner.texts_embedded, inner.images_embedded) == (0, 2)


def test_the_usage_cap_stops_before_the_call_that_would_cross_it(tmp_path):
    inner = MeteredFake()
    embedder = cached(inner, cache_at(tmp_path), token_cap=50)
    embedder.embed_documents(["x" * 40])  # about 20 tokens with the overhead: under the cap
    with pytest.raises(UsageCapReached, match="cap of 50 tokens"):
        embedder.embed_documents(["y" * 400])
    assert inner.texts_embedded == 1

    pixels = cached(MeteredFake(), cache_at(tmp_path / "p"), pixel_cap=10)
    with pytest.raises(UsageCapReached, match="pixels"):
        pixels.embed_images([fixture_image("project-2020", RECORDS[2].id)])


def test_the_cache_must_match_the_embedder(tmp_path):
    with pytest.raises(ValueError, match="another model or dimension"):
        cached(MeteredFake(dim=8), cache_at(tmp_path, dim=16))


# --- the plan -----------------------------------------------------------------------------------


def test_the_plan_counts_projects_and_subtracts_the_cache(tmp_path):
    cache = cache_at(tmp_path)
    plan = make_plan(TARGET, RECORDS, COLORS, image_for, cache, dim=8)
    with_photo = sum(1 for r in RECORDS if image_for(r.id))
    assert (plan.products, plan.with_photo, plan.color_rows) == (len(RECORDS), with_photo, 50)
    assert plan.texts_to_embed == len(RECORDS) and plan.texts_cached == 0
    assert plan.projected_tokens >= sum(len(render_document(r)) // 4 for r in RECORDS)
    assert plan.projected_pixels > 0
    assert plan.problems() == []

    warm_cache(RECORDS, COLORS, image_for, cached(MeteredFake(), cache))
    again = make_plan(TARGET, RECORDS, COLORS, image_for, cache, dim=8)
    assert (again.texts_to_embed, again.photos_to_embed) == (0, 0)
    assert (again.projected_tokens, again.projected_pixels) == (0, 0)
    assert again.texts_cached == len(RECORDS)


def test_the_storage_estimate_is_what_build_index_writes_plus_the_id_indexes(tmp_path):
    db = FakeDatabase()
    plan = make_plan(TARGET, RECORDS, COLORS, image_for, cache_at(tmp_path), dim=8)
    build_index(
        RECORDS,
        COLORS,
        image_for,
        FakeEmbedder(8),
        db,
        catalog="project-2020",
        render=lambda record, color: render_document(record, color, DEFAULT_FIELDS),
    )

    def written(name):
        return sum(len(bson.encode(doc)) for doc in db[name].docs.values())

    assert plan.products_bytes == written(PRODUCTS)
    assert plan.vectors_bytes == written(VECTORS)
    stored = len(db[PRODUCTS].docs) + len(db[VECTORS].docs)
    assert plan.index_bytes == INDEX_BYTES_PER_DOC * stored
    assert plan.stored_mb == pytest.approx(
        (written(PRODUCTS) + written(VECTORS)) / 1e6 + plan.index_bytes / 1e6
    )


def test_the_plan_refuses_over_the_usage_cap_and_over_the_storage_budget(tmp_path, monkeypatch):
    cache = cache_at(tmp_path)
    tight = make_plan(TARGET, RECORDS, COLORS, image_for, cache, dim=8, usage_cap=1e-9)
    assert any("text tokens is over this run's cap" in p for p in tight.problems())
    assert any("pixels is over this run's cap" in p for p in tight.problems())

    monkeypatch.setattr(build, "STORAGE_BUDGET_MB", 0.001)
    over = make_plan(TARGET, RECORDS, COLORS, image_for, cache, dim=8)
    (problem,) = over.problems()
    assert "over the 0 MB budget" in problem and "schema" in problem


def test_the_write_is_staged_only_when_two_copies_fit(tmp_path, monkeypatch):
    plan = make_plan(TARGET, RECORDS, COLORS, image_for, cache_at(tmp_path), dim=8)
    assert plan.staged
    monkeypatch.setattr(build, "STORAGE_BUDGET_MB", plan.stored_mb * 1.5)
    assert not plan.staged and plan.problems() == []
    assert "in place" in "\n".join(plan.lines())


# --- the build ----------------------------------------------------------------------------------


def test_every_vector_is_embedded_before_the_database_is_touched(tmp_path):
    events: list[tuple] = []
    db = FakeDatabase()
    db.events = events
    embedder = cached(MeteredFake(events=events), cache_at(tmp_path))

    stats = run_build(TARGET, RECORDS, COLORS, image_for, embedder, db)

    first_db = next(i for i, e in enumerate(events) if not e[0].startswith("embed"))
    assert all(e[0].startswith("embed") for e in events[:first_db])
    assert not any(e[0].startswith("embed") for e in events[first_db:])  # writes read the cache
    assert stats.products == len(RECORDS)
    assert stats.missing_images == len(NO_PHOTO)
    assert is_live_new_catalog(db)


def test_a_staged_rebuild_writes_beside_the_live_catalog_then_swaps(tmp_path):
    db = live_catalog(tmp_path)
    inner = MeteredFake()
    stats = run_build(TARGET, RECORDS, COLORS, image_for, cached(inner, cache_at(tmp_path)), db)

    names = [(e[0], e[1]) for e in db.events]
    first_drop = names.index(("drop_search_index", PRODUCTS))
    # every write lands in the staging collections while the live catalog still has its indexes
    assert {c for op, c in names[:first_drop] if op == "insert"} == {
        PRODUCTS + STAGING_SUFFIX,
        VECTORS + STAGING_SUFFIX,
    }
    assert ("rename", VECTORS + STAGING_SUFFIX) in names[first_drop:]
    assert names.index(("rename", PRODUCTS + STAGING_SUFFIX)) < names.index(
        ("create_search_index", PRODUCTS)
    )
    assert is_live_new_catalog(db)
    assert PRODUCTS + STAGING_SUFFIX not in db.collections
    info = db[BUILD_INFO].docs["current"]
    assert (info["model"], info["dim"], info["products"]) == ("voyage-multimodal-3.5", 8, 50)
    assert info["fields"] == list(DEFAULT_FIELDS) and info["write"] == "staged"
    assert info["vectors"] == stats.vectors
    assert inner.texts_embedded == len(RECORDS) - 10  # the first ten came from the cache


def test_hitting_the_cap_while_embedding_leaves_the_database_untouched(tmp_path):
    db = live_catalog(tmp_path / "live")
    embedder = cached(MeteredFake(), cache_at(tmp_path), pixel_cap=1)
    with pytest.raises(BuildFailed, match="was not touched") as failed:
        run_build(TARGET, RECORDS, COLORS, image_for, embedder, db)
    assert failed.value.cause.startswith("UsageCapReached")
    assert db.events == [] and is_live_old_catalog(db)


# --- failures while writing (I1) ----------------------------------------------------------------


def test_a_failure_while_writing_the_staged_copy_leaves_the_live_catalog_serving(tmp_path):
    db = live_catalog(tmp_path)
    db.faults[("insert", VECTORS + STAGING_SUFFIX)] = {1}  # products written, then the link drops
    with pytest.raises(
        BuildFailed, match="was not changed: the old catalog still serves"
    ) as failed:
        run_build(TARGET, RECORDS, COLORS, image_for, cached(MeteredFake(), cache_at(tmp_path)), db)
    assert is_live_old_catalog(db)
    assert PRODUCTS + STAGING_SUFFIX not in db.collections  # the partial copy is dropped
    assert failed.value.cause == "AutoReconnect"  # a pymongo error by its type: no host names
    assert not failed.value.interrupted


def test_a_failure_in_the_swap_before_data_moves_restores_the_old_search_indexes(tmp_path):
    db = live_catalog(tmp_path)
    db.faults[("rename", VECTORS + STAGING_SUFFIX)] = {1}
    with pytest.raises(BuildFailed, match="still holds the old catalog .* restored"):
        run_build(TARGET, RECORDS, COLORS, image_for, cached(MeteredFake(), cache_at(tmp_path)), db)
    assert is_live_old_catalog(db)  # searchable again, with the definitions it had


def test_a_failure_after_the_data_moved_is_finished_when_it_can_be(tmp_path):
    db = live_catalog(tmp_path)
    db.faults[("create_search_index", VECTORS)] = {1}  # the new vector index fails once
    stats = run_build(
        TARGET, RECORDS, COLORS, image_for, cached(MeteredFake(), cache_at(tmp_path)), db
    )
    assert stats.products == len(RECORDS)
    assert is_live_new_catalog(db)


def test_a_failure_between_the_two_renames_is_finished(tmp_path):
    db = live_catalog(tmp_path)
    db.faults[("rename", PRODUCTS + STAGING_SUFFIX)] = {1}  # vectors moved, products not yet
    run_build(TARGET, RECORDS, COLORS, image_for, cached(MeteredFake(), cache_at(tmp_path)), db)
    assert is_live_new_catalog(db)


def test_when_finishing_fails_too_the_message_says_the_catalog_is_unsearchable(tmp_path):
    db = live_catalog(tmp_path)
    db.faults[("create_search_index", VECTORS)] = {1, 2}  # fails, and again on the retry
    with pytest.raises(BuildFailed, match="holds the new catalog, but finishing it failed"):
        run_build(TARGET, RECORDS, COLORS, image_for, cached(MeteredFake(), cache_at(tmp_path)), db)
    assert set(db[PRODUCTS].docs) == {r.id for r in RECORDS}


def test_a_failure_while_writing_in_place_says_the_catalog_is_partial(tmp_path):
    db = live_catalog(tmp_path)
    db.faults[("insert", VECTORS)] = {1}  # the in-place write: the old catalog is already gone
    with pytest.raises(BuildFailed, match="holds part of the new catalog and no search index"):
        run_build(
            TARGET,
            RECORDS,
            COLORS,
            image_for,
            cached(MeteredFake(), cache_at(tmp_path)),
            db,
            staged=False,
        )


def test_an_in_place_rebuild_that_succeeds_is_complete(tmp_path):
    db = live_catalog(tmp_path)
    run_build(
        TARGET,
        RECORDS,
        COLORS,
        image_for,
        cached(MeteredFake(), cache_at(tmp_path)),
        db,
        staged=False,
    )
    assert is_live_new_catalog(db)
    assert db[BUILD_INFO].docs["current"]["write"] == "in place"


def test_ctrl_c_while_writing_the_staged_copy_is_reported_as_interrupted(tmp_path, monkeypatch):
    db = live_catalog(tmp_path)

    def interrupt(*args, **kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(build, "build_index", interrupt)
    with pytest.raises(BuildFailed) as failed:
        run_build(TARGET, RECORDS, COLORS, image_for, cached(MeteredFake(), cache_at(tmp_path)), db)
    assert failed.value.interrupted and is_live_old_catalog(db)


def test_waiting_for_dropped_search_indexes_gives_up_after_the_timeout():
    class Sticky(FakeDatabase):
        def __getitem__(self, name):
            collection = super().__getitem__(name)
            collection.drop_search_index = lambda index_name: None  # never goes away
            return collection

    db = Sticky()
    db[PRODUCTS].search_indexes["keyword"] = {"name": "keyword"}
    with pytest.raises(TimeoutError, match="not removed in time"):
        build.drop_search_indexes(db, timeout_s=0)


# --- the command --------------------------------------------------------------------------------


@pytest.fixture
def command(tmp_path, monkeypatch):
    """`main` over the fixture catalog, with photos from the fixtures, a data directory in
    tmp_path, and Voyage and Mongo replaced by fakes that record whether they were used."""
    used: dict[str, int] = {"voyage": 0, "mongo": 0}
    monkeypatch.setattr(build, "load_records", lambda catalog, data_dir: list(RECORDS))
    monkeypatch.setattr(build, "load_colors", lambda path: list(COLORS))
    monkeypatch.setattr(build, "photo_reader", lambda catalog, data_dir: image_for)

    def fake_voyage(key, dim):
        used["voyage"] += 1
        return MeteredFake(dim=dim)

    databases: dict[str, FakeDatabase] = {}

    class FakeClient:
        def __init__(self, uri, **_):
            used["mongo"] += 1

        def __getitem__(self, name):
            return databases.setdefault(name, FakeDatabase())

        def close(self):
            pass

    import pymongo

    import nackshop.retrieval.embedder as embedder_module

    monkeypatch.setattr(embedder_module, "VoyageEmbedder", fake_voyage)
    monkeypatch.setattr(pymongo, "MongoClient", FakeClient)

    def run(*argv, **settings):
        values = {
            "data_dir": tmp_path,
            "mongo_uri_project": "mongodb://user:secret-password@cluster-a.example/",
            "voyage_api_key": "pa-secret-key",
        } | settings
        return build.main(list(argv), settings=Settings(_env_file=None, **values))

    return SimpleNamespace(run=run, used=used, databases=databases, data_dir=tmp_path)


def test_a_dry_run_embeds_nothing_connects_to_nothing_and_writes_nothing(command, capsys):
    assert command.run("--catalog", "project-2020", "--dry-run") == 0
    out = capsys.readouterr().out
    assert "Dry run: nothing was embedded or written." in out
    assert "projected Voyage use" in out and "stored data" in out
    assert "Voyage use already on this account: not tracked here" in out
    assert "write: staged" in out
    assert command.used == {"voyage": 0, "mongo": 0}
    assert not (command.data_dir / "embeddings").exists()
    assert "secret" not in out


def test_a_real_build_needs_yes(command, capsys):
    assert command.run("--catalog", "project-2020") == 1
    assert "Add --yes" in capsys.readouterr().err
    assert command.used == {"voyage": 0, "mongo": 0}


def test_a_build_with_yes_writes_the_catalog_database(command, capsys):
    assert command.run("--catalog", "project-2020", "--dim", "512", "--yes") == 0
    out = capsys.readouterr().out
    assert "Built project-2020 into adsp32027_project" in out
    db = command.databases["adsp32027_project"]
    assert len(db[PRODUCTS].docs) == len(RECORDS)
    assert db[BUILD_INFO].docs["current"]["dim"] == 512
    assert "secret" not in out


def test_the_limit_is_refused_without_a_dry_run(command, capsys):
    for argv in (("--limit", "5", "--yes"), ("--limit", "5")):
        assert command.run("--catalog", "project-2020", *argv) == 2
        assert "allowed only with --dry-run" in capsys.readouterr().err
    assert command.used == {"voyage": 0, "mongo": 0}
    assert command.databases == {}


def test_the_limit_with_a_dry_run_plans_only_the_first_records(command, capsys):
    assert command.run("--catalog", "project-2020", "--limit", "5", "--dry-run") == 0
    assert "products 5;" in capsys.readouterr().out


def test_a_failed_write_prints_what_happened_and_the_command_that_finishes(command, capsys):
    assert command.run("--catalog", "project-2020", "--dim", "512", "--yes") == 0
    db = command.databases["adsp32027_project"]
    db.faults[("insert", VECTORS + STAGING_SUFFIX)] = {2}
    capsys.readouterr()

    assert command.run("--catalog", "project-2020", "--dim", "512", "--yes") == 1
    err = capsys.readouterr().err
    assert "FAILED (AutoReconnect)" in err and "the old catalog still serves" in err
    assert "To finish, run: make index CATALOG=project-2020 DIM=512 YES=1" in err
    assert "nothing is embedded twice" in err
    assert HOST not in err and "secret" not in err
    assert command.used["voyage"] == 2  # a Voyage client is built, but the cache answers it all


def test_a_layout_over_the_budget_is_refused_before_anything_runs(command, capsys, monkeypatch):
    monkeypatch.setattr(build, "STORAGE_BUDGET_MB", 0.001)
    assert command.run("--catalog", "project-2020", "--yes") == 1
    assert "over the 0 MB budget" in capsys.readouterr().err
    assert command.used == {"voyage": 0, "mongo": 0}
    assert command.run("--catalog", "project-2020", "--dry-run") == 1


def test_a_missing_connection_string_is_named_and_nothing_runs(command, capsys):
    assert command.run("--catalog", "extended-2023", "--yes") == 1
    err = capsys.readouterr().err
    assert "MONGO_URI_EXTENDED is not set" in err
    assert command.used == {"voyage": 0, "mongo": 0}


def test_a_missing_key_stops_a_build_that_needs_voyage(command, capsys):
    assert command.run("--catalog", "project-2020", "--yes", voyage_api_key=None) == 1
    assert "VOYAGE_API_KEY is not set" in capsys.readouterr().err
    assert command.used == {"voyage": 0, "mongo": 0}


def test_a_fully_cached_build_needs_no_key(command, capsys):
    assert command.run("--catalog", "project-2020", "--dim", "512", "--yes") == 0
    assert (
        command.run("--catalog", "project-2020", "--dim", "512", "--yes", voyage_api_key=None) == 0
    )
    assert command.used["voyage"] == 1


@pytest.mark.parametrize(
    ("variables", "wanted", "unwanted"),
    [
        (("YES=1",), "--yes", "--dry-run"),
        (("YES=0",), None, "--yes"),
        (("DRY_RUN=1",), "--dry-run", "--yes"),
        (("DRY_RUN=0",), None, "--dry-run"),
    ],
)
def test_the_make_target_passes_a_flag_only_for_1(variables, wanted, unwanted):
    shown = subprocess.run(
        ["make", "-n", "-s", "index", "CATALOG=project-2020", *variables],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert "--catalog project-2020" in shown
    if wanted:
        assert wanted in shown
    assert unwanted not in shown


def test_photo_pixels_reads_the_size():
    buffer = io.BytesIO()
    Image.new("RGB", (30, 20)).save(buffer, "JPEG")
    assert build.photo_pixels(buffer.getvalue()) == 600


def test_the_progress_log_counts_documents_and_photos(tmp_path):
    embedder = cached(MeteredFake(), cache_at(tmp_path))
    warm_cache(RECORDS, COLORS, image_for, embedder)
    progress: Progress = embedder.progress
    assert (progress.texts, progress.total_texts) == (len(RECORDS), len(RECORDS))
    assert progress.images == progress.total_images == sum(1 for r in RECORDS if image_for(r.id))

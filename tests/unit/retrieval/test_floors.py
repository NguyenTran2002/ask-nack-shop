"""Unit tests for the relevance floor of `AtlasRetriever.search`: the vector search is replaced by
fixed scores, so no Atlas, no model and no network."""

import pytest

from nackshop.contracts.retrieval import Hit, SearchFilters, SearchRequest
from nackshop.retrieval import search as search_module
from nackshop.retrieval.schema import VECTORS
from nackshop.retrieval.search import VOYAGE_512_FLOORS, AtlasRetriever, Floors

CATALOG = "project-2020"


class TinyEmbedder:
    model, dim = "tiny", 2

    def embed_query(self, text):
        return [1.0, 0.0]

    def embed_images(self, images):
        return [[0.0, 1.0] for _ in images]


def _retriever(monkeypatch, per_query, floors):
    """A retriever whose n-th vector search (text first, then photo) returns `per_query[n]`."""
    calls = iter(per_query)
    monkeypatch.setattr(
        AtlasRetriever, "_nearest", staticmethod(lambda vectors, query, query_filter: next(calls))
    )

    def hits(self, pool):
        return [
            Hit(product_id=pid, catalog=catalog, score=score, title=pid)
            for (catalog, pid), score in pool
        ]

    monkeypatch.setattr(AtlasRetriever, "_hits", hits)
    return AtlasRetriever({CATALOG: {VECTORS: object()}}, TinyEmbedder(), floors=floors)


def _search(retriever, *, text=None, image=None):
    request = SearchRequest(text=text, image=image, filters=SearchFilters(catalogs=[CATALOG]), k=10)
    return [hit.product_id for hit in retriever.search(request)]


def test_without_floors_weak_matches_are_returned(monkeypatch):
    retriever = _retriever(monkeypatch, [{"AAAAAAAAAA": 0.9, "BBBBBBBBBB": 0.55}], None)

    assert _search(retriever, text="mug") == ["AAAAAAAAAA", "BBBBBBBBBB"]


def test_a_text_floor_drops_weak_products_and_may_return_nothing(monkeypatch):
    strong = _retriever(
        monkeypatch, [{"AAAAAAAAAA": 0.9, "BBBBBBBBBB": 0.55, "CCCCCCCCCC": 0.7}], Floors(text=0.7)
    )
    assert _search(strong, text="mug") == ["AAAAAAAAAA", "CCCCCCCCCC"]  # 0.7 itself passes

    weak = _retriever(monkeypatch, [{"AAAAAAAAAA": 0.6, "BBBBBBBBBB": 0.55}], Floors(text=0.7))
    assert _search(weak, text="a boat engine") == []


def test_a_photo_search_uses_the_photo_floor_not_the_text_floor(monkeypatch):
    floors = Floors(text=0.9, photo=0.6)
    retriever = _retriever(monkeypatch, [{"AAAAAAAAAA": 0.65, "BBBBBBBBBB": 0.5}], floors)

    assert _search(retriever, image=b"photo") == ["AAAAAAAAAA"]


def test_a_kind_without_a_floor_is_not_cut(monkeypatch):
    retriever = _retriever(monkeypatch, [{"AAAAAAAAAA": 0.1}], Floors(text=0.7, photo=None))

    assert _search(retriever, image=b"photo") == ["AAAAAAAAAA"]


def test_with_text_and_photo_the_scores_must_clear_their_floors_on_average(monkeypatch):
    floors = Floors(text=0.7, photo=0.7)
    text = {"AAAAAAAAAA": 0.9, "BBBBBBBBBB": 0.72, "CCCCCCCCCC": 0.8}
    photo = {"AAAAAAAAAA": 0.55, "BBBBBBBBBB": 0.6, "CCCCCCCCCC": 0.5}
    # margins: A +0.20 - 0.15 = +0.05 (kept), B +0.02 - 0.10 = -0.08, C +0.10 - 0.20 = -0.10
    retriever = _retriever(monkeypatch, [text, photo], floors)

    assert _search(retriever, text="mug", image=b"photo") == ["AAAAAAAAAA"]


def test_the_score_of_a_hit_is_still_the_plain_sum(monkeypatch):
    retriever = _retriever(
        monkeypatch, [{"AAAAAAAAAA": 0.9}, {"AAAAAAAAAA": 0.8}], Floors(text=0.7, photo=0.7)
    )
    request = SearchRequest(
        text="mug", image=b"photo", filters=SearchFilters(catalogs=[CATALOG]), k=5
    )

    (hit,) = retriever.search(request)

    assert hit.score == pytest.approx(1.7)


def test_the_measured_floors_are_a_valid_score_between_zero_and_one():
    for floor in (VOYAGE_512_FLOORS.text, VOYAGE_512_FLOORS.photo):
        assert floor is not None and 0.5 < floor < 1.0
    assert search_module.VOYAGE_512_FLOORS is VOYAGE_512_FLOORS

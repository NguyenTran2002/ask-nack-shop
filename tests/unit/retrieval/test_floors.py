"""Unit tests for the relevance floor of `AtlasRetriever.search`: the vector search is replaced by
fixed scores, so no Atlas, no model and no network."""

import pytest

from nackshop.contracts.products import Price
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
    assert VOYAGE_512_FLOORS.sorted_within is not None and 0 < VOYAGE_512_FLOORS.sorted_within < 0.5
    assert search_module.VOYAGE_512_FLOORS is VOYAGE_512_FLOORS


def _priced_retriever(monkeypatch, scores, floors, prices):
    """Like `_retriever`, but each hit carries a price, so a price sort has something to order."""
    retriever = _retriever(monkeypatch, [scores], floors)

    def hits(self, pool):
        return [
            Hit(
                product_id=pid,
                catalog=catalog,
                score=score,
                title=pid,
                price=Price(low=prices[pid], high=prices[pid], raw="$", listed_year=2020),
            )
            for (catalog, pid), score in pool
        ]

    monkeypatch.setattr(AtlasRetriever, "_hits", hits)
    return retriever


def _sorted_search(retriever, sort):
    request = SearchRequest(
        text="bike helmet", filters=SearchFilters(catalogs=[CATALOG]), sort=sort, k=10
    )
    return [hit.product_id for hit in retriever.search(request)]


def test_a_price_sort_keeps_only_products_close_to_the_best_match(monkeypatch):
    scores = {"AAAAAAAAAA": 0.84, "BBBBBBBBBB": 0.80, "CCCCCCCCCC": 0.75}  # C is off-topic
    prices = {"AAAAAAAAAA": 23.0, "BBBBBBBBBB": 17.0, "CCCCCCCCCC": 6.0}
    near = _priced_retriever(monkeypatch, scores, Floors(sorted_within=0.05), prices)
    assert _sorted_search(near, "price_asc") == ["BBBBBBBBBB", "AAAAAAAAAA"]  # not the $6 one

    loose = _priced_retriever(monkeypatch, scores, Floors(), prices)
    assert _sorted_search(loose, "price_asc") == ["CCCCCCCCCC", "BBBBBBBBBB", "AAAAAAAAAA"]


def test_the_closeness_limit_does_not_apply_to_a_relevance_search(monkeypatch):
    scores = {"AAAAAAAAAA": 0.84, "CCCCCCCCCC": 0.75}
    prices = {"AAAAAAAAAA": 23.0, "CCCCCCCCCC": 6.0}
    retriever = _priced_retriever(monkeypatch, scores, Floors(sorted_within=0.05), prices)

    assert _sorted_search(retriever, "relevance") == ["AAAAAAAAAA", "CCCCCCCCCC"]


def test_the_closeness_limit_counts_once_per_query_vector(monkeypatch):
    floors = Floors(sorted_within=0.05)
    retriever = _retriever(
        monkeypatch,
        [{"AAAAAAAAAA": 0.84, "BBBBBBBBBB": 0.76}, {"AAAAAAAAAA": 0.80, "BBBBBBBBBB": 0.72}],
        floors,
    )
    request = SearchRequest(
        text="mug",
        image=b"photo",
        filters=SearchFilters(catalogs=[CATALOG]),
        sort="rating",
        k=10,
    )

    # the sums are 1.64 and 1.48, 0.16 apart: more than 0.05 x 2 queries, so B is left out
    assert [hit.product_id for hit in retriever.search(request)] == ["AAAAAAAAAA"]

"""A vector whose product document is missing (a rebuild in progress) is skipped, not an error.
Fake collections only: no Atlas, no model and no network."""

import logging

from nackshop.contracts.products import Price, ProductRecord
from nackshop.retrieval.schema import PRODUCTS
from nackshop.retrieval.search import AtlasRetriever

CATALOG = "project-2020"


class FakeProducts:
    def __init__(self, docs):
        self.docs = docs

    def find(self, query, projection):
        wanted = set(query["_id"]["$in"])
        return [doc for doc in self.docs if doc["_id"] in wanted]


def _doc(product_id):
    record = ProductRecord(
        id=product_id,
        catalog=CATALOG,
        title=f"Title {product_id}",
        category_path=["Home"],
        price=Price(low=5.0, high=5.0, raw="$5.00", listed_year=2020),
    )
    return {"_id": product_id, "record": record.model_dump(mode="json")}


def test_a_vector_without_its_product_document_is_skipped_with_one_warning(caplog):
    retriever = AtlasRetriever({CATALOG: {PRODUCTS: FakeProducts([_doc("AAAAAAAAAA")])}}, None)
    pool = [((CATALOG, "AAAAAAAAAA"), 0.9), ((CATALOG, "GONEGONE01"), 0.8)]

    with caplog.at_level(logging.WARNING, logger="nackshop.retrieval"):
        hits = retriever._hits(pool)

    assert [hit.product_id for hit in hits] == ["AAAAAAAAAA"]
    [record] = caplog.records
    assert record.levelno == logging.WARNING and "GONEGONE01" in record.getMessage()


def test_every_document_missing_gives_no_hits_and_no_error():
    retriever = AtlasRetriever({CATALOG: {PRODUCTS: FakeProducts([])}}, None)

    assert retriever._hits([((CATALOG, "GONEGONE01"), 0.8)]) == []

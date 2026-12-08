"""The retrieval layer over Atlas: the agent's store tools (Retrieval seat)."""

from collections.abc import Mapping

from pymongo.database import Database

from nackshop.contracts.products import Catalog, ProductRecord
from nackshop.contracts.retrieval import (
    Embedder,
    FacetCount,
    FacetRequest,
    Hit,
    SearchRequest,
)
from nackshop.contracts.stub import stub


@stub
class AtlasRetriever:
    """The `Retriever` contract over the databases `build_index` loaded, one per catalog. Filters,
    sorts and facets follow F23 (`nackshop.testing.retriever.FixtureRetriever`); a search over
    both catalogs ranks their hits together; `get_products` keeps the order asked and drops
    unknown IDs.

    Acceptance test: tests/acceptance/retrieval/test_index_and_search.py (`make test-atlas`).
    """

    def __init__(self, dbs: Mapping[Catalog, Database], embedder: Embedder):
        raise NotImplementedError

    def search(self, request: SearchRequest) -> list[Hit]:
        raise NotImplementedError

    def facets(self, request: FacetRequest) -> list[FacetCount]:
        raise NotImplementedError

    def get_products(self, ids: list[str]) -> list[ProductRecord]:
        raise NotImplementedError

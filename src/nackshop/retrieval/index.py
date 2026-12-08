"""Index builds: one catalog's products, vectors and search indexes into a database (Retrieval
seat)."""

from collections.abc import Callable

from pymongo.database import Database

from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.products import Catalog, ProductRecord
from nackshop.contracts.retrieval import Embedder, IndexStats
from nackshop.contracts.stub import stub


@stub
def build_index(
    records: list[ProductRecord],
    colors: list[ColorRecord],
    image_for: Callable[[str], bytes | None],
    embedder: Embedder,
    db: Database,
    *,
    catalog: Catalog,
    render: Callable[[ProductRecord, ColorRecord | None], str],
) -> IndexStats:
    """Load one catalog into `db`: each product's document (`render(record, its color row or
    None)`) and main photo (`image_for(product_id)`, None when there is none) embedded with
    `embedder`, plus the vector and keyword indexes. Returns once every product is searchable.

    Acceptance test: tests/acceptance/retrieval/test_index_and_search.py (`make test-atlas`).
    """
    raise NotImplementedError

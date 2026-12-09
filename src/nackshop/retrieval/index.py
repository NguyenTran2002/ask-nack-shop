"""Index builds: one catalog's products, vectors and search indexes into a database (Retrieval
seat). The stored shape is described in `nackshop.retrieval.schema`."""

import time
from collections.abc import Callable, Iterator, Sequence
from typing import Any

from pymongo.database import Database
from pymongo.operations import SearchIndexModel

from nackshop.contracts.colors import ColorRecord
from nackshop.contracts.products import Catalog, ProductRecord
from nackshop.contracts.retrieval import Embedder, IndexStats
from nackshop.retrieval.schema import (
    FILTER_FIELDS,
    KEYWORD_INDEX,
    PRODUCTS,
    VECTOR_INDEX,
    VECTORS,
    filter_fields,
    product_document,
    quantize,
)

TEXT_BATCH = 128  # documents per embedder call
IMAGE_BATCH = 32  # photos per embedder call
INSERT_BATCH = 500  # documents per insert
INDEX_TIMEOUT_S = 1800.0  # a 75,000-product catalog takes minutes to index


def _chunks[T](items: Sequence[T], size: int) -> Iterator[Sequence[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


def _check_vectors(vectors: list[list[float]], expected: int, dim: int, what: str) -> None:
    if len(vectors) != expected:
        raise ValueError(f"the embedder returned {len(vectors)} {what} vectors for {expected}")
    for vector in vectors:
        if len(vector) != dim:
            raise ValueError(
                f"the embedder returned a {len(vector)}-dimension {what} vector, not {dim}"
            )


def _wait_until_queryable(db: Database, names: dict[str, str], timeout: float) -> None:
    """Wait until each search index (collection name -> index name) can be queried."""
    deadline = time.monotonic() + timeout
    for collection, name in names.items():
        while True:
            index = next(iter(list(db[collection].list_search_indexes(name))), None)
            if index is not None and index.get("queryable"):
                break
            if index is not None and index.get("status") == "FAILED":
                raise RuntimeError(
                    f"search index {name!r} on {collection!r} failed: {index.get('message')}"
                )
            if time.monotonic() > deadline:
                status = index.get("status") if index else "not listed"
                raise TimeoutError(
                    f"search index {name!r} on {collection!r} not queryable in {timeout:.0f} s "
                    f"({status})"
                )
            time.sleep(0.5)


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

    Rebuilds from scratch: the `products` and `vectors` collections (and their search indexes) in
    `db` are dropped first, so run it against a database made for this catalog. Vectors are
    stored 8-bit (`schema.quantize`). Raises ValueError for a record outside `catalog`, a
    repeated product ID, or vectors of the wrong size.

    Acceptance test: tests/acceptance/retrieval/test_index_and_search.py (`make test-atlas`).
    """
    ids = [record.id for record in records]
    if len(set(ids)) != len(ids):
        repeated = sorted({pid for pid in ids if ids.count(pid) > 1})
        raise ValueError(f"repeated product IDs in the {catalog} records: {repeated[:5]}")
    wrong = [record.id for record in records if record.catalog != catalog]
    if wrong:
        raise ValueError(f"records from another catalog than {catalog}: {wrong[:5]}")
    color_of = {color.product_id: color for color in colors}
    dim = embedder.dim

    db.drop_collection(PRODUCTS)
    db.drop_collection(VECTORS)
    products, vectors = db[PRODUCTS], db[VECTORS]

    n_vectors = missing_images = 0
    for batch in _chunks(records, TEXT_BATCH):
        colors_here = [color_of.get(record.id) for record in batch]
        documents = [
            render(record, color) for record, color in zip(batch, colors_here, strict=True)
        ]
        text_vectors = embedder.embed_documents(documents)
        _check_vectors(text_vectors, len(batch), dim, "document")

        product_docs: list[dict[str, Any]] = []
        vector_docs: list[dict[str, Any]] = []
        photos: list[tuple[ProductRecord, ColorRecord | None, bytes]] = []
        for record, color, document, vector in zip(
            batch, colors_here, documents, text_vectors, strict=True
        ):
            product_docs.append(product_document(record, color, document))
            vector_docs.append(
                {
                    "_id": f"{record.id}:text",
                    "product_id": record.id,
                    "kind": "text",
                    "embedding": quantize(vector),
                    **filter_fields(record, color),
                }
            )
            photo = image_for(record.id)
            if photo:
                photos.append((record, color, photo))
            else:
                missing_images += 1

        for group in _chunks(photos, IMAGE_BATCH):
            image_vectors = embedder.embed_images([photo for _, _, photo in group])
            _check_vectors(image_vectors, len(group), dim, "photo")
            for (record, color, _), vector in zip(group, image_vectors, strict=True):
                vector_docs.append(
                    {
                        "_id": f"{record.id}:image",
                        "product_id": record.id,
                        "kind": "image",
                        "embedding": quantize(vector),
                        **filter_fields(record, color),
                    }
                )

        for docs, collection in ((product_docs, products), (vector_docs, vectors)):
            for part in _chunks(docs, INSERT_BATCH):
                collection.insert_many(list(part), ordered=False)
        n_vectors += len(vector_docs)

    products.create_search_index(
        SearchIndexModel(
            {
                "mappings": {
                    "dynamic": False,
                    "fields": {
                        "title": {"type": "string"},
                        "document": {"type": "string"},
                        "brand": {"type": "string"},
                    },
                }
            },
            name=KEYWORD_INDEX,
            type="search",
        )
    )
    vectors.create_search_index(
        SearchIndexModel(
            {
                "fields": [
                    {
                        "type": "vector",
                        "path": "embedding",
                        "numDimensions": dim,
                        "similarity": "cosine",
                    },
                    *({"type": "filter", "path": field} for field in FILTER_FIELDS),
                ]
            },
            name=VECTOR_INDEX,
            type="vectorSearch",
        )
    )
    _wait_until_queryable(db, {PRODUCTS: KEYWORD_INDEX, VECTORS: VECTOR_INDEX}, INDEX_TIMEOUT_S)

    return IndexStats(
        catalog=catalog,
        products=len(records),
        vectors=n_vectors,
        dim=dim,
        missing_images=missing_images,
    )

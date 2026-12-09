"""Shared helpers of the agent's unit tests: a fake catalog database as `build_index` leaves it
(for the retriever wiring, F44). Test modules import them with
`from tests.unit.agent.conftest import ...`."""

from bson.binary import Binary, BinaryVectorDtype

from nackshop.retrieval.schema import KEYWORD_INDEX, PRODUCTS, VECTOR_INDEX, VECTORS


class FakeCollection:
    def __init__(self, docs=(), indexes=(), error: Exception | None = None):
        self.docs = list(docs)
        self.indexes = list(indexes)
        self.error = error
        self.inserted: list[dict] = []

    def _check(self):
        if self.error is not None:
            raise self.error

    def estimated_document_count(self):
        self._check()
        return len(self.docs)

    def find_one(self, filter=None, projection=None):
        self._check()
        return self.docs[0] if self.docs else None

    def list_search_indexes(self, name=None):
        self._check()
        return iter([index for index in self.indexes if name is None or index["name"] == name])

    # What MongoLedger uses, for the services tests
    def create_index(self, *args, **kwargs):
        return "time_1"

    def insert_one(self, doc):
        self.inserted.append(doc)


class FakeDatabase:
    def __init__(self, name: str, collections: dict[str, FakeCollection] | None = None):
        self.name = name
        self.collections = collections or {}

    def __getitem__(self, name: str) -> FakeCollection:
        return self.collections.setdefault(name, FakeCollection())


def int8_vector(dim: int) -> Binary:
    return Binary.from_vector([1] * dim, BinaryVectorDtype.INT8)


def vector_index(dim=1024, *, queryable=True, status="READY", path="embedding") -> dict:
    fields = [
        {"type": "vector", "path": path, "numDimensions": dim, "similarity": "cosine"},
        {"type": "filter", "path": "price_low"},
    ]
    return {
        "name": VECTOR_INDEX,
        "status": status,
        "queryable": queryable,
        "latestDefinition": {"fields": fields},
    }


def keyword_index(*, queryable=True, status="READY") -> dict:
    return {
        "name": KEYWORD_INDEX,
        "status": status,
        "queryable": queryable,
        "latestDefinition": {"mappings": {"dynamic": False}},
    }


def catalog_db(
    name="adsp32027_project",
    *,
    dim=1024,
    products=3,
    stored_dim: int | None = None,
    vectors=True,
    vector=None,
    keyword=None,
    error: Exception | None = None,
) -> FakeDatabase:
    """A database as `build_index` leaves it: products, vectors and both search indexes, unless
    an argument takes one away."""
    stored = int8_vector(dim if stored_dim is None else stored_dim)
    return FakeDatabase(
        name,
        {
            PRODUCTS: FakeCollection(
                [{"_id": f"B00000000{i}"} for i in range(products)],
                [keyword_index()] if keyword is None else keyword,
                error,
            ),
            VECTORS: FakeCollection(
                [{"_id": "B000000000:text", "embedding": stored}] if vectors else [],
                [vector_index(dim)] if vector is None else vector,
                error,
            ),
        },
    )

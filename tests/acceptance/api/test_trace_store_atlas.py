"""The Mongo trace store on local Atlas (`make up`)."""

import uuid
from datetime import UTC, datetime

import pytest
from pymongo import MongoClient

from nackshop.api.store import MongoTraceStore, TraceStore
from nackshop.config import get_settings

pytestmark = pytest.mark.atlas


def test_mongo_trace_store_inserts_a_doc_retrievable_by_id():
    client = MongoClient(get_settings().local_mongo_uri, tz_aware=True)
    name = f"traces_test_{uuid.uuid4().hex[:8]}"
    try:
        store = MongoTraceStore(client[name])
        assert isinstance(store, TraceStore)
        doc = {
            "_id": "t1",
            "created_at": datetime(2026, 12, 8, 12, 0, tzinfo=UTC),
            "messages": [{"role": "user", "content": "a lamp"}],
            "events": [{"type": "citation", "product_id": "1604189274"}],
        }
        store.log_turn(doc)
        assert client[name]["traces"].find_one({"_id": "t1"}) == doc
        other = MongoTraceStore(client[name], collection="elsewhere")
        other.log_turn({"_id": "t2"})
        assert client[name]["elsewhere"].count_documents({}) == 1
    finally:
        client.drop_database(name)
        client.close()

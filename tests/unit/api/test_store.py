from nackshop.api.store import MemoryTraceStore, TraceStore


def test_memory_trace_store_keeps_docs():
    store = MemoryTraceStore()
    assert isinstance(store, TraceStore)
    store.log_turn({"_id": "t1", "messages": []})
    store.log_turn({"_id": "t2", "messages": []})
    assert [d["_id"] for d in store.docs] == ["t1", "t2"]
    assert MemoryTraceStore().docs == []

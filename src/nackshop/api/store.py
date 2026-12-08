"""Where the API logs one document per chat turn (ARCHITECTURE.md Section 9).

The API calls `log_turn` after the answer has streamed and treats any exception as a logging
failure: a broken store never breaks a chat. Documents arrive already redacted.
"""

from typing import Protocol, runtime_checkable

from pymongo.database import Database


@runtime_checkable
class TraceStore(Protocol):
    def log_turn(self, doc: dict) -> None: ...


class MemoryTraceStore:
    """Keeps the documents in `docs` (tests, local runs)."""

    def __init__(self) -> None:
        self.docs: list[dict] = []

    def log_turn(self, doc: dict) -> None:
        self.docs.append(doc)


class MongoTraceStore:
    """One document per turn in a collection of `adsp32027_live`. The constructor makes no
    database call."""

    def __init__(self, db: Database, collection: str = "traces") -> None:
        self._collection = db[collection]

    def log_turn(self, doc: dict) -> None:
        self._collection.insert_one(doc)

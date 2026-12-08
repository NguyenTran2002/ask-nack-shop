"""Ledger stores: in memory (tests, local runs) and on MongoDB (production, `adsp32027_live`)."""

import logging
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from pymongo.database import Database

from nackshop.contracts.ledger import LedgerEntry

log = logging.getLogger(__name__)

_DAY_FORMAT = "%Y-%m-%d"


def _start_of_day_utc(since: date, tz: str) -> datetime:
    return datetime.combine(since, time.min, ZoneInfo(tz)).astimezone(UTC)


class InMemoryLedger:
    """A `Ledger` that keeps entries in `entries`."""

    def __init__(self) -> None:
        self.entries: list[LedgerEntry] = []

    def record(self, entry: LedgerEntry) -> None:
        self.entries.append(entry)

    def spend_by_day(self, since: date, tz: str) -> dict[str, float]:
        start = _start_of_day_utc(since, tz)
        zone = ZoneInfo(tz)
        spend: dict[str, float] = {}
        for entry in self.entries:
            if entry.time >= start:
                day = entry.time.astimezone(zone).strftime(_DAY_FORMAT)
                spend[day] = spend.get(day, 0.0) + entry.cost_usd
        return spend


class MongoLedger:
    """A `Ledger` on a MongoDB collection, one document per paid call.

    Gotcha: build the `MongoClient` with `tz_aware=True`. Without it pymongo hands back naive
    datetimes, and the day boundaries in `spend_by_day` are computed on timezone-aware times.

    The constructor makes no database call. The index on `time` is created lazily, on the first
    `record`; a failure there is logged as a warning and never raised.
    """

    def __init__(self, db: Database, collection: str = "ledger") -> None:
        self._collection = db[collection]
        self._indexed = False

    def record(self, entry: LedgerEntry) -> None:
        if not self._indexed:
            self._indexed = True  # try once; a failing index must not block recording
            try:
                self._collection.create_index("time")
            except Exception as error:
                log.warning("ledger: could not create the index on time: %s", error)
        self._collection.insert_one(entry.model_dump())

    def spend_by_day(self, since: date, tz: str) -> dict[str, float]:
        pipeline = [
            {"$match": {"time": {"$gte": _start_of_day_utc(since, tz)}}},
            {
                "$group": {
                    "_id": {
                        "$dateToString": {"format": _DAY_FORMAT, "date": "$time", "timezone": tz}
                    },
                    "cost_usd": {"$sum": "$cost_usd"},
                }
            },
        ]
        return {row["_id"]: row["cost_usd"] for row in self._collection.aggregate(pipeline)}

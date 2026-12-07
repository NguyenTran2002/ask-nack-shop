# /// script
# requires-python = ">=3.12"
# dependencies = ["pymongo>=4.10"]
# ///
"""Check Atlas connection strings without printing any secret.

Usage (from the repo root):

    uv run tools/check_atlas.py [--env .env] [--key MONGO_URI_EXTENDED] [--db adsp32027_extended]
                                [--write-test] [--index-test]

For each MONGO_URI_* in the env file (or only --key): ping, show the user and its roles, and
optionally try a write (insert and delete one document in a scratch collection) and a vector
search index (create and drop) in --db. Prints hosts and user names, never passwords.
"""

import argparse
import re
import sys
import time
from pathlib import Path

from pymongo import MongoClient
from pymongo.errors import OperationFailure, PyMongoError
from pymongo.operations import SearchIndexModel

SCRATCH = "_atlas_check"


def load(env: Path) -> dict[str, str]:
    out = {}
    for line in env.read_text().splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            if k.strip().startswith("MONGO_URI") and v.strip():
                out[k.strip()] = v.strip()
    return out


def redact(uri: str) -> str:
    return re.sub(r"://([^:/@]+):[^@]+@", r"://\1:***@", uri)


def check(name: str, uri: str, db: str | None, write: bool, index: bool) -> bool:
    print(f"\n{name}: {redact(uri)}")
    ok = True
    try:
        client = MongoClient(uri, serverSelectionTimeoutMS=10000)
        client.admin.command("ping")
        status = client.admin.command("connectionStatus", showPrivileges=False)
        users = status["authInfo"]["authenticatedUsers"]
        roles = [f"{r['role']}@{r['db']}" for r in status["authInfo"]["authenticatedUserRoles"]]
        print(f"  ping ok | user {', '.join(u['user'] for u in users)} | roles: {', '.join(roles)}")
    except PyMongoError as e:
        print(f"  FAILED to connect: {type(e).__name__}: {str(e)[:160]}")
        return False
    if db and write:
        try:
            coll = client[db][SCRATCH]
            coll.insert_one({"check": True})
            coll.delete_many({"check": True})
            print(f"  write to {db}: allowed")
        except OperationFailure as e:
            print(f"  write to {db}: denied ({e.code})")
    if db and index:
        try:
            coll = client[db][SCRATCH]
            coll.insert_one({"check": True, "v": [0.1, 0.2]})
            model = SearchIndexModel(
                definition={
                    "fields": [
                        {"type": "vector", "path": "v", "numDimensions": 2, "similarity": "cosine"}
                    ]
                },
                name="atlas_check_index",
                type="vectorSearch",
            )
            coll.create_search_index(model)
            time.sleep(2)
            listed = "atlas_check_index" in [i["name"] for i in coll.list_search_indexes()]
            print(f"  create vector search index in {db}: allowed (listed: {listed})")
            coll.drop_search_index("atlas_check_index")
        except OperationFailure as e:
            print(f"  create vector search index in {db}: denied ({e.code}: {str(e)[:120]})")
            ok = False
        finally:
            try:
                client[db][SCRATCH].drop()
            except PyMongoError:
                pass
    client.close()
    return ok


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--env", default=".env")
    p.add_argument("--key")
    p.add_argument("--db")
    p.add_argument("--write-test", action="store_true")
    p.add_argument("--index-test", action="store_true")
    a = p.parse_args()
    uris = load(Path(a.env))
    if a.key:
        uris = {a.key: uris[a.key]} if a.key in uris else {}
    if not uris:
        sys.exit(f"No MONGO_URI_* values found in {a.env}")
    results = [check(k, v, a.db, a.write_test, a.index_test) for k, v in uris.items()]
    sys.exit(0 if all(results) else 1)


if __name__ == "__main__":
    main()

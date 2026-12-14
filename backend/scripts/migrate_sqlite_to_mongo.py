"""One-time idempotent migration script: copy local SQLite data into MongoDB Atlas.

Usage (from backend/):
    MONGODB_URI="mongodb+srv://..." python scripts/migrate_sqlite_to_mongo.py
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.store import _get_mongo_db, close_mongo, ping_mongo  # noqa: E402


def _rows(conn: sqlite3.Connection, table: str) -> list[dict]:
    try:
        cur = conn.execute(f"SELECT * FROM {table}")
    except sqlite3.OperationalError:
        return []
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def migrate(sqlite_path: str) -> dict[str, int]:
    if not os.path.isfile(sqlite_path):
        raise FileNotFoundError(f"SQLite file not found: {sqlite_path}")
    ping_mongo()
    mdb = _get_mongo_db()
    conn = sqlite3.connect(sqlite_path)
    counts: dict[str, int] = {}
    try:
        for table in (
            "users",
            "profiles",
            "investments",
            "transactions",
            "alert_states",
            "recovery_codes",
            "import_jobs",
            "import_items",
        ):
            rows = _rows(conn, table)
            for row in rows:
                if "id" in row and row["id"] is not None:
                    mdb[table].update_one({"id": row["id"]}, {"$set": row}, upsert=True)
            if rows and "id" in rows[0]:
                max_id = max(int(r["id"]) for r in rows if r.get("id") is not None)
                mdb["counters"].update_one(
                    {"_id": table},
                    {"$max": {"seq": max_id}},
                    upsert=True,
                )
            counts[table] = len(rows)
    finally:
        conn.close()
        close_mongo()
    return counts


def main() -> None:
    parser = argparse.ArgumentParser(description="Migrate InvestTrack SQLite DB to MongoDB Atlas.")
    parser.add_argument(
        "--sqlite-path",
        default=os.path.join(os.path.dirname(__file__), "..", "investtrack.db"),
        help="Path to SQLite database file",
    )
    args = parser.parse_args()
    summary = migrate(os.path.abspath(args.sqlite_path))
    print("SQLite -> MongoDB migration complete:", summary)


if __name__ == "__main__":
    main()

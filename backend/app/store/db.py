"""SQLite connection + schema.

The IR is blob-by-id (whole-document JSON, one row per paper); caches are KV
point lookups (DESIGN_DECISIONS §7). SQLite is the faithful dev stand-in for
Postgres+JSONB.
"""

import pathlib
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    id         TEXT PRIMARY KEY,
    filename   TEXT NOT NULL,
    status     TEXT NOT NULL,
    error      TEXT,
    ir         TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS work_cache (
    key        TEXT PRIMARY KEY,
    work       TEXT NOT NULL,
    fetched_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS resolution_cache (
    fingerprint      TEXT PRIMARY KEY,
    external_id      TEXT,
    match_confidence REAL,
    checked_at       TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def connect(db_path: str) -> sqlite3.Connection:
    path = pathlib.Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False assumes all access happens on the async event loop
    # (async endpoints + async background tasks). Adding sync endpoints (threadpool)
    # would need per-thread connections or a lock.
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn

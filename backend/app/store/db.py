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
    progress_done  INTEGER,
    progress_total INTEGER,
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
CREATE TABLE IF NOT EXISTS reviews (
    id             TEXT PRIMARY KEY,
    paper_id       TEXT NOT NULL,
    status         TEXT NOT NULL,
    error          TEXT,
    result         TEXT,
    progress_done  INTEGER,
    progress_total INTEGER,
    created_at     TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS commands (
    id         TEXT PRIMARY KEY,
    paper_id   TEXT NOT NULL,
    command    TEXT NOT NULL,
    intent     TEXT,
    status     TEXT NOT NULL,
    error      TEXT,
    ops        TEXT,
    diff       TEXT,
    warnings   TEXT,
    applied_block_ids TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS claim_verification_cache (
    claim_fingerprint TEXT NOT NULL,
    external_id       TEXT NOT NULL,
    verdict           TEXT NOT NULL,
    evidence          TEXT,
    model             TEXT,
    checked_at        TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (claim_fingerprint, external_id)
);
"""


def _ensure_column(conn: sqlite3.Connection, table: str, column: str, decl: str) -> None:
    """Tiny forward-only migration: dev DBs predate newly added columns."""
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def connect(db_path: str) -> sqlite3.Connection:
    path = pathlib.Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # check_same_thread=False assumes all access happens on the async event loop
    # (async endpoints + async background tasks). Adding sync endpoints (threadpool)
    # would need per-thread connections or a lock.
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    _ensure_column(conn, "papers", "progress_done", "INTEGER")
    _ensure_column(conn, "papers", "progress_total", "INTEGER")
    _ensure_column(conn, "commands", "applied_block_ids", "TEXT")
    return conn

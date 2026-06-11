"""Cross-document work cache (DESIGN_DECISIONS §5.1).

Keyed by cache key string — canonically the work's external id; resolve also
stores `doi:<doi>` alias rows so repeat lookups skip the network entirely.
"""

import sqlite3

from app.external.models import Work


class WorkCache:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def get(self, key: str) -> Work | None:
        row = self._conn.execute(
            "SELECT work FROM work_cache WHERE key = ?", (key,)
        ).fetchone()
        return Work.model_validate_json(row[0]) if row else None

    def put(self, key: str, work: Work) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO work_cache (key, work) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET work = excluded.work, "
                "fetched_at = CURRENT_TIMESTAMP",
                (key, work.model_dump_json()),
            )

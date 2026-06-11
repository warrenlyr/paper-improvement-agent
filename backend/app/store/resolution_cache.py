"""Cache of resolve decisions, keyed by reference fingerprint.

A row with external_id NULL is an honest cached no-match (checked_at allows a
future re-check policy). This is what makes re-uploading the same paper cheap:
the title-search path never re-runs for a fingerprint we already decided.
"""

import sqlite3

from pydantic import BaseModel


class CachedResolution(BaseModel):
    external_id: str | None
    match_confidence: float | None


class ResolutionCache:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def get(self, fingerprint: str) -> CachedResolution | None:
        row = self._conn.execute(
            "SELECT external_id, match_confidence FROM resolution_cache WHERE fingerprint = ?",
            (fingerprint,),
        ).fetchone()
        if row is None:
            return None
        return CachedResolution(external_id=row[0], match_confidence=row[1])

    def put(
        self, fingerprint: str, external_id: str | None, match_confidence: float | None
    ) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO resolution_cache (fingerprint, external_id, match_confidence) "
                "VALUES (?, ?, ?) "
                "ON CONFLICT(fingerprint) DO UPDATE SET external_id = excluded.external_id, "
                "match_confidence = excluded.match_confidence, checked_at = CURRENT_TIMESTAMP",
                (fingerprint, external_id, match_confidence),
            )

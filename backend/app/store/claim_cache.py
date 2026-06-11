"""Claim-verification cache, keyed by (claim_fingerprint, external_id).

A verdict only holds for the exact (claim, work) pair it was checked for
(SYSTEM_DESIGN §2.1). `unverifiable` is cached too; checked_at allows a later
re-check policy since abstract availability can change.
"""

import sqlite3

from pydantic import BaseModel

from app.agent.models import Verdict


def claim_fingerprint(text: str) -> str:
    """Readable stable identity for a claim: lowercase, whitespace-collapsed."""
    return " ".join(text.lower().split())


class CachedVerdict(BaseModel):
    verdict: Verdict
    evidence: str = ""


class ClaimVerificationCache:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def get(self, fingerprint: str, external_id: str) -> CachedVerdict | None:
        row = self._conn.execute(
            "SELECT verdict, evidence FROM claim_verification_cache "
            "WHERE claim_fingerprint = ? AND external_id = ?",
            (fingerprint, external_id),
        ).fetchone()
        if row is None:
            return None
        return CachedVerdict(verdict=row[0], evidence=row[1] or "")

    def put(
        self, fingerprint: str, external_id: str, verdict: Verdict, evidence: str, model: str
    ) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO claim_verification_cache "
                "(claim_fingerprint, external_id, verdict, evidence, model) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(claim_fingerprint, external_id) DO UPDATE SET "
                "verdict = excluded.verdict, evidence = excluded.evidence, "
                "model = excluded.model, checked_at = CURRENT_TIMESTAMP",
                (fingerprint, external_id, verdict, evidence, model),
            )

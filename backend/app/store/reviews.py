"""Review jobs: one row per requested review, findings stored as JSON."""

import sqlite3
from enum import StrEnum

from pydantic import BaseModel

from app.agent.models import ReviewResult


class ReviewStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ReviewRecord(BaseModel):
    id: str
    paper_id: str
    status: ReviewStatus
    error: str | None = None
    result: ReviewResult | None = None
    progress_done: int | None = None
    progress_total: int | None = None


class ReviewStore:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def create(self, review_id: str, paper_id: str) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO reviews (id, paper_id, status) VALUES (?, ?, ?)",
                (review_id, paper_id, ReviewStatus.RUNNING),
            )

    def set_status(self, review_id: str, status: ReviewStatus, error: str | None = None) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE reviews SET status = ?, error = ? WHERE id = ?",
                (status, error, review_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"set_status: no review with id {review_id!r}")

    def set_progress(self, review_id: str, done: int, total: int) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE reviews SET progress_done = ?, progress_total = ? WHERE id = ?",
                (done, total, review_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"set_progress: no review with id {review_id!r}")

    def save_result(self, review_id: str, result: ReviewResult) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE reviews SET result = ? WHERE id = ?",
                (result.model_dump_json(), review_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"save_result: no review with id {review_id!r}")

    def latest(self, paper_id: str) -> ReviewRecord | None:
        row = self._conn.execute(
            "SELECT id, paper_id, status, error, result, progress_done, progress_total "
            "FROM reviews WHERE paper_id = ? ORDER BY rowid DESC LIMIT 1",
            (paper_id,),
        ).fetchone()
        if row is None:
            return None
        return ReviewRecord(
            id=row[0],
            paper_id=row[1],
            status=row[2],
            error=row[3],
            result=ReviewResult.model_validate_json(row[4]) if row[4] else None,
            progress_done=row[5],
            progress_total=row[6],
        )

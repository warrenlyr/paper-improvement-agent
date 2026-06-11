"""Paper sessions: whole-IR-as-JSON, one row per paper (DESIGN_DECISIONS §7)."""

import sqlite3
from enum import StrEnum

from pydantic import BaseModel

from app.ir.models import Document


class PaperStatus(StrEnum):
    PARSING = "parsing"
    RESOLVING = "resolving"
    READY = "ready"
    FAILED = "failed"


class PaperRecord(BaseModel):
    id: str
    filename: str
    status: PaperStatus
    error: str | None = None
    progress_done: int | None = None
    progress_total: int | None = None


class PaperStore:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def create(self, paper_id: str, filename: str) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO papers (id, filename, status) VALUES (?, ?, ?)",
                (paper_id, filename, PaperStatus.PARSING),
            )

    def set_status(
        self, paper_id: str, status: PaperStatus, error: str | None = None
    ) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE papers SET status = ?, error = ? WHERE id = ?",
                (status, error, paper_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"set_status: no paper with id {paper_id!r}")

    def save_ir(self, paper_id: str, doc: Document) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE papers SET ir = ? WHERE id = ?",
                (doc.model_dump_json(), paper_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"save_ir: no paper with id {paper_id!r}")

    def set_progress(self, paper_id: str, done: int, total: int) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE papers SET progress_done = ?, progress_total = ? WHERE id = ?",
                (done, total, paper_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"set_progress: no paper with id {paper_id!r}")

    def get(self, paper_id: str) -> PaperRecord | None:
        row = self._conn.execute(
            "SELECT id, filename, status, error, progress_done, progress_total"
            " FROM papers WHERE id = ?",
            (paper_id,),
        ).fetchone()
        if row is None:
            return None
        return PaperRecord(
            id=row[0],
            filename=row[1],
            status=row[2],
            error=row[3],
            progress_done=row[4],
            progress_total=row[5],
        )

    def load_ir(self, paper_id: str) -> Document | None:
        row = self._conn.execute(
            "SELECT ir FROM papers WHERE id = ?", (paper_id,)
        ).fetchone()
        if row is None or row[0] is None:
            return None
        return Document.model_validate_json(row[0])

"""Command jobs: one row per NL command; ops/diff stored as JSON until applied."""

import json
import sqlite3
from enum import StrEnum

from pydantic import BaseModel, Field

from app.edit.models import EditOp


class CommandStatus(StrEnum):
    RUNNING = "running"
    PROPOSED = "proposed"
    APPLIED = "applied"
    REJECTED = "rejected"
    FAILED = "failed"


class CommandRecord(BaseModel):
    id: str
    paper_id: str
    command: str
    intent: str | None = None
    status: CommandStatus
    error: str | None = None
    ops: list[EditOp] = Field(default_factory=list)
    diff: list[dict] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    applied_block_ids: list[str] | None = None


class CommandStore:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def create(self, command_id: str, paper_id: str, command: str) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO commands (id, paper_id, command, status) VALUES (?, ?, ?, ?)",
                (command_id, paper_id, command, CommandStatus.RUNNING),
            )

    def save_proposal(
        self, command_id: str, *, intent: str, ops: list[EditOp],
        diff: list[dict], warnings: list[str],
    ) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE commands SET intent = ?, ops = ?, diff = ?, warnings = ?, "
                "status = ? WHERE id = ?",
                (
                    intent,
                    json.dumps([op.model_dump(mode="json") for op in ops]),
                    json.dumps(diff),
                    json.dumps(warnings),
                    CommandStatus.PROPOSED,
                    command_id,
                ),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"save_proposal: no command with id {command_id!r}")

    def set_status(
        self, command_id: str, status: CommandStatus, error: str | None = None
    ) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE commands SET status = ?, error = ? WHERE id = ?",
                (status, error, command_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"set_status: no command with id {command_id!r}")

    def mark_applied(self, command_id: str, applied_block_ids: list[str]) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE commands SET status = ?, applied_block_ids = ? WHERE id = ?",
                (CommandStatus.APPLIED, json.dumps(applied_block_ids), command_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"mark_applied: no command with id {command_id!r}")

    def get(self, command_id: str) -> CommandRecord | None:
        row = self._conn.execute(
            f"SELECT {_COLS} FROM commands WHERE id = ?", (command_id,)
        ).fetchone()
        return _to_record(row)

    def latest(self, paper_id: str) -> CommandRecord | None:
        row = self._conn.execute(
            f"SELECT {_COLS} FROM commands WHERE paper_id = ? ORDER BY rowid DESC LIMIT 1",
            (paper_id,),
        ).fetchone()
        return _to_record(row)


_COLS = "id, paper_id, command, intent, status, error, ops, diff, warnings, applied_block_ids"


def _to_record(row) -> CommandRecord | None:
    if row is None:
        return None
    return CommandRecord(
        id=row[0], paper_id=row[1], command=row[2], intent=row[3], status=row[4],
        error=row[5],
        ops=[EditOp.model_validate(o) for o in json.loads(row[6] or "[]")],
        diff=json.loads(row[7] or "[]"),
        warnings=json.loads(row[8] or "[]"),
        applied_block_ids=json.loads(row[9]) if row[9] else None,
    )

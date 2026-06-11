"""Command API: NL command -> async job -> proposed ChangeSet + diff -> approve/reject.

Approval re-validates against the CURRENT stored IR before applying, so a
stale or violating change set is never applied (SYSTEM_DESIGN §4.3 step 6)."""

import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel

from app.agent.commands import run_command
from app.agent.steps import command_steps
from app.api.diffvm import build_diff
from app.edit.apply import apply_ops
from app.edit.validate import validate_change
from app.store.commands import CommandRecord, CommandStatus
from app.store.papers import PaperStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/papers/{paper_id}/command", tags=["commands"])


class CommandRequest(BaseModel):
    command: str


class ApproveRequest(BaseModel):
    block_ids: list[str] | None = None  # None/omitted = apply every proposed block


class CommandResponse(BaseModel):
    id: str
    status: CommandStatus
    command: str
    intent: str | None = None
    error: str | None = None
    diff: list[dict] = []
    warnings: list[str] = []
    applied_block_ids: list[str] | None = None


def _to_response(rec: CommandRecord) -> CommandResponse:
    return CommandResponse(
        id=rec.id, status=rec.status, command=rec.command, intent=rec.intent,
        error=rec.error, diff=rec.diff, warnings=rec.warnings,
        applied_block_ids=rec.applied_block_ids,
    )


@router.post("", response_model=CommandResponse, status_code=202)
async def request_command(
    paper_id: str, body: CommandRequest, background: BackgroundTasks, request: Request
) -> CommandResponse:
    state = request.app.state
    record = state.papers.get(paper_id)
    if record is None:
        raise HTTPException(status_code=404, detail="unknown paper id")
    if record.status != PaperStatus.READY:
        raise HTTPException(status_code=409, detail=f"paper is {record.status}, not ready")
    if state.claude is None:
        raise HTTPException(
            status_code=503,
            detail="ANTHROPIC_API_KEY is not configured; commands are unavailable",
        )
    existing = state.commands.latest(paper_id)
    if existing is not None and existing.status == CommandStatus.RUNNING:
        raise HTTPException(status_code=409, detail="a command is already running")
    command_id = uuid.uuid4().hex
    state.commands.create(command_id, paper_id, body.command)
    background.add_task(run_command_job, command_id, paper_id, body.command, state)
    return CommandResponse(id=command_id, status=CommandStatus.RUNNING, command=body.command)


@router.get("", response_model=CommandResponse)
async def get_command(paper_id: str, request: Request) -> CommandResponse:
    rec = request.app.state.commands.latest(paper_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="no command for this paper")
    return _to_response(rec)


@router.post("/{command_id}/approve", response_model=CommandResponse)
async def approve_command(
    paper_id: str, command_id: str, request: Request, body: ApproveRequest | None = None
) -> CommandResponse:
    state = request.app.state
    rec = state.commands.get(command_id)
    if rec is None or rec.paper_id != paper_id:
        raise HTTPException(status_code=404, detail="unknown command id")
    if rec.status != CommandStatus.PROPOSED:
        raise HTTPException(status_code=409, detail=f"command is {rec.status}, not proposed")
    ops = rec.ops
    subset_requested = body is not None and body.block_ids is not None
    if subset_requested:
        wanted = set(body.block_ids)
        if not wanted:
            raise HTTPException(status_code=400, detail="block_ids is empty — nothing selected")
        unknown = sorted(wanted - {op.block_id for op in rec.ops if op.block_id is not None})
        if unknown:
            raise HTTPException(status_code=400, detail=f"unknown block ids: {unknown}")
        # INSERT_TEXT ops (block_id=None) are not subset-addressable — full approve only.
        ops = [op for op in rec.ops if op.block_id in wanted]
    doc = state.papers.load_ir(paper_id)
    after = apply_ops(doc, ops)
    violations = validate_change(doc, after, ops)
    if violations:
        if not subset_requested:
            # whole proposal invalid against current IR — nothing left to try
            state.commands.set_status(command_id, CommandStatus.FAILED,
                                      error="; ".join(violations))
        # subset failure leaves the command PROPOSED so another subset / full
        # approve can still be tried.
        raise HTTPException(status_code=409, detail={"violations": violations})
    # two commits (save IR, flip status); combined-tx is a prod hardening item
    state.papers.save_ir(paper_id, after)
    state.commands.mark_applied(command_id,
                                [op.block_id for op in ops if op.block_id is not None])
    logger.info("command applied paper=%s command=%s ops=%d/%d", paper_id, command_id,
                len(ops), len(rec.ops))
    return _to_response(state.commands.get(command_id))


@router.post("/{command_id}/reject", response_model=CommandResponse)
async def reject_command(paper_id: str, command_id: str, request: Request) -> CommandResponse:
    state = request.app.state
    rec = state.commands.get(command_id)
    if rec is None or rec.paper_id != paper_id:
        raise HTTPException(status_code=404, detail="unknown command id")
    if rec.status != CommandStatus.PROPOSED:
        raise HTTPException(status_code=409, detail=f"command is {rec.status}, not proposed")
    state.commands.set_status(command_id, CommandStatus.REJECTED)
    return _to_response(state.commands.get(command_id))


async def run_command_job(command_id: str, paper_id: str, command: str, state) -> None:
    commands = state.commands
    try:
        doc = state.papers.load_ir(paper_id)
        if doc is None:
            raise RuntimeError("paper has no stored IR")
        logger.info("command started paper=%s: %.80s", paper_id, command)
        proposal = await run_command(
            doc, command, steps=command_steps(state.claude),
            openalex=state.openalex, s2=state.s2,
        )
        if proposal.violations:
            raise RuntimeError("guard violations: " + "; ".join(proposal.violations))
        after = apply_ops(doc, proposal.ops)
        diff = build_diff(doc, after, proposal.ops, style="ieee")
        commands.save_proposal(command_id, intent=proposal.intent, ops=proposal.ops,
                               diff=diff, warnings=proposal.warnings)
        logger.info("command proposed paper=%s ops=%d warnings=%d", paper_id,
                    len(proposal.ops), len(proposal.warnings))
    except Exception as exc:  # noqa: BLE001 — surfaced honestly, never stuck "running"
        logger.exception("command failed paper=%s", paper_id)
        commands.set_status(command_id, CommandStatus.FAILED, error=f"command failed: {exc}")

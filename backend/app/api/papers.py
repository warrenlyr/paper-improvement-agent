"""Papers API: upload -> background parse+resolve -> poll status -> view model."""

import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, UploadFile
from pydantic import BaseModel

from app.api.viewmodel import PaperVM, build_view
from app.external.resolve import resolve_references
from app.parser.grobid import GrobidError
from app.parser.pipeline import parse_pdf
from app.references.render import SUPPORTED_STYLES
from app.store.papers import PaperStatus

router = APIRouter(prefix="/api/papers", tags=["papers"])


class UploadResponse(BaseModel):
    id: str
    status: PaperStatus


class PaperResponse(BaseModel):
    id: str
    filename: str
    status: PaperStatus
    error: str | None = None
    paper: PaperVM | None = None


@router.post("", response_model=UploadResponse)
async def upload_paper(
    file: UploadFile, background: BackgroundTasks, request: Request
) -> UploadResponse:
    pdf_bytes = await file.read()
    filename = file.filename or "paper.pdf"
    paper_id = uuid.uuid4().hex
    state = request.app.state
    state.papers.create(paper_id, filename)
    background.add_task(process_paper, paper_id, pdf_bytes, filename, state)
    return UploadResponse(id=paper_id, status=PaperStatus.PARSING)


@router.get("/{paper_id}", response_model=PaperResponse)
async def get_paper(paper_id: str, request: Request, style: str = "ieee") -> PaperResponse:
    if style not in SUPPORTED_STYLES:
        raise HTTPException(
            status_code=400,
            detail=f"unsupported style {style!r}; supported: {', '.join(SUPPORTED_STYLES)}",
        )
    state = request.app.state
    record = state.papers.get(paper_id)
    if record is None:
        raise HTTPException(status_code=404, detail="unknown paper id")
    paper = None
    if record.status == PaperStatus.READY:
        doc = state.papers.load_ir(paper_id)
        if doc is not None:
            paper = build_view(doc, style)
    return PaperResponse(
        id=record.id,
        filename=record.filename,
        status=record.status,
        error=record.error,
        paper=paper,
    )


async def process_paper(paper_id: str, pdf_bytes: bytes, filename: str, state) -> None:
    papers = state.papers
    try:
        doc = await parse_pdf(pdf_bytes, filename, state.settings)
        papers.save_ir(paper_id, doc)
        papers.set_status(paper_id, PaperStatus.RESOLVING)
        await resolve_references(doc, state.openalex, state.s2, state.work_cache, state.resolution_cache)
        papers.save_ir(paper_id, doc)
        papers.set_status(paper_id, PaperStatus.READY)
    except GrobidError as exc:
        papers.set_status(paper_id, PaperStatus.FAILED, error=str(exc))
    except Exception as exc:  # noqa: BLE001 — surfaced honestly, never stuck in "parsing"
        papers.set_status(paper_id, PaperStatus.FAILED, error=f"unexpected error: {exc}")

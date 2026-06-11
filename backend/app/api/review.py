"""Review API: request a review (async job) and poll its findings."""

import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel

from app.agent.models import ReviewResult
from app.agent.review import review_paper
from app.agent.steps import claude_steps
from app.store.papers import PaperStatus
from app.store.reviews import ReviewStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/papers/{paper_id}/review", tags=["review"])


class ReviewResponse(BaseModel):
    id: str
    status: ReviewStatus
    error: str | None = None
    result: ReviewResult | None = None
    progress_done: int | None = None
    progress_total: int | None = None


@router.post("", response_model=ReviewResponse, status_code=202)
async def request_review(
    paper_id: str, background: BackgroundTasks, request: Request
) -> ReviewResponse:
    state = request.app.state
    record = state.papers.get(paper_id)
    if record is None:
        raise HTTPException(status_code=404, detail="unknown paper id")
    if record.status != PaperStatus.READY:
        raise HTTPException(status_code=409, detail=f"paper is {record.status}, not ready")
    if state.claude is None:
        raise HTTPException(
            status_code=503,
            detail="ANTHROPIC_API_KEY is not configured; review is unavailable",
        )
    existing = state.reviews.latest(paper_id)
    if existing is not None and existing.status == ReviewStatus.RUNNING:
        raise HTTPException(status_code=409, detail="a review is already running for this paper")
    review_id = uuid.uuid4().hex
    state.reviews.create(review_id, paper_id)
    background.add_task(run_review, review_id, paper_id, state)
    return ReviewResponse(id=review_id, status=ReviewStatus.RUNNING)


@router.get("", response_model=ReviewResponse)
async def get_review(paper_id: str, request: Request) -> ReviewResponse:
    record = request.app.state.reviews.latest(paper_id)
    if record is None:
        raise HTTPException(status_code=404, detail="no review for this paper")
    return ReviewResponse(
        id=record.id,
        status=record.status,
        error=record.error,
        result=record.result,
        progress_done=record.progress_done,
        progress_total=record.progress_total,
    )


async def run_review(review_id: str, paper_id: str, state) -> None:
    reviews = state.reviews
    try:
        doc = state.papers.load_ir(paper_id)
        if doc is None:
            raise RuntimeError("paper has no stored IR")
        logger.info("review started paper=%s review=%s", paper_id, review_id)
        result = await review_paper(
            doc,
            steps=claude_steps(state.claude),
            openalex=state.openalex,
            s2=state.s2,
            work_cache=state.work_cache,
            claim_cache=state.claim_cache,
            model_name=state.settings.anthropic_model,
            progress_cb=lambda done, total: reviews.set_progress(review_id, done, total),
        )
        reviews.save_result(review_id, result)
        reviews.set_status(review_id, ReviewStatus.DONE)
        logger.info(
            "review done paper=%s findings=%d claims=%d",
            paper_id, len(result.findings), result.stats.claims_total,
        )
    except Exception as exc:  # noqa: BLE001 — surfaced honestly, never stuck "running"
        logger.exception("review failed paper=%s", paper_id)
        reviews.set_status(review_id, ReviewStatus.FAILED, error=f"review failed: {exc}")

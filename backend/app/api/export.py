"""Export API: the current IR as LaTeX, every reference included."""

from fastapi import APIRouter, HTTPException, Request, Response

from app.export.latex import export_latex
from app.references.render import SUPPORTED_STYLES
from app.store.papers import PaperStatus

router = APIRouter(prefix="/api/papers/{paper_id}/export", tags=["export"])


@router.get("")
async def export_paper(paper_id: str, request: Request, style: str = "ieee") -> Response:
    if style not in SUPPORTED_STYLES:
        raise HTTPException(status_code=400, detail=f"unsupported style {style!r}")
    state = request.app.state
    record = state.papers.get(paper_id)
    if record is None:
        raise HTTPException(status_code=404, detail="unknown paper id")
    if record.status != PaperStatus.READY:
        raise HTTPException(status_code=409, detail=f"paper is {record.status}, not ready")
    doc = state.papers.load_ir(paper_id)
    tex = export_latex(doc, style=style)
    filename = (record.filename.rsplit(".", 1)[0] or "paper") + ".tex"
    return Response(
        content=tex,
        media_type="application/x-tex",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )

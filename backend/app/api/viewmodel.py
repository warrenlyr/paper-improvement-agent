"""View model: assembled per request from the IR — never stored (SYSTEM_DESIGN §4.5).

Body renders by walking inline nodes (TextRun -> text, CitationNode -> the
citeproc label for its reference). Uncited references remain visible in the
reference list (decision 2026-06-10) even though the rendered bibliography is
cited-only.
"""

from typing import Literal

from pydantic import BaseModel

from app.ir.models import Document, ParseReport, ParseStatus, Resolution
from app.references.render import render_document


class RunVM(BaseModel):
    kind: Literal["text", "citation"]
    text: str | None = None
    citation_id: str | None = None
    label: str | None = None
    reference_ids: list[str] | None = None


class BlockVM(BaseModel):
    id: str
    runs: list[RunVM]


class SectionVM(BaseModel):
    id: str
    heading: str
    blocks: list[BlockVM]


class ReferenceVM(BaseModel):
    id: str
    raw_string: str
    title: str | None = None
    year: int | None = None
    parse_status: ParseStatus
    parse_confidence: float
    cited: bool
    resolution: Resolution


class PaperVM(BaseModel):
    title: str
    authors: list[str]
    abstract: str
    style: str
    sections: list[SectionVM]
    references: list[ReferenceVM]
    bibliography: list[str]
    parse_report: ParseReport


def _csl_year(csl: dict) -> int | None:
    """Safe year extraction — guards malformed date-parts like [] or [[]]."""
    date_parts = (csl.get("issued") or {}).get("date-parts") or [[None]]
    return date_parts[0][0] if date_parts[0] else None


def build_view(doc: Document, style: str) -> PaperVM:
    rendered = render_document(doc, style)
    anchors = {c.id: c for c in doc.citations}
    cited_ref_ids = {rid for c in doc.citations for rid in c.reference_ids}

    sections = []
    for section in doc.sections:
        blocks = []
        for block in section.blocks:
            runs = []
            for node in block.content:
                if node.kind == "text":
                    runs.append(RunVM(kind="text", text=node.text))
                else:
                    anchor = anchors.get(node.citation_id)
                    runs.append(
                        RunVM(
                            kind="citation",
                            citation_id=node.citation_id,
                            label=rendered.labels.get(node.citation_id, "[?]"),
                            reference_ids=anchor.reference_ids if anchor else [],
                        )
                    )
            blocks.append(BlockVM(id=block.id, runs=runs))
        sections.append(SectionVM(id=section.id, heading=section.heading, blocks=blocks))

    references = [
        ReferenceVM(
            id=ref.id,
            raw_string=ref.raw_string,
            title=ref.csl.get("title"),
            year=_csl_year(ref.csl),
            parse_status=ref.parse_status,
            parse_confidence=ref.parse_confidence,
            cited=ref.id in cited_ref_ids,
            resolution=ref.resolution,
        )
        for ref in doc.references
    ]

    return PaperVM(
        title=doc.metadata.title,
        authors=doc.metadata.authors,
        # sec-abstract renders in the body; blank the metadata copy so the
        # frontend doesn't show the abstract twice.
        abstract=(
            ""
            if any(s.id == "sec-abstract" for s in doc.sections)
            else doc.metadata.abstract
        ),
        style=style,
        sections=sections,
        references=references,
        bibliography=rendered.bibliography,
        parse_report=doc.parse_report,
    )

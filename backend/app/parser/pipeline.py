"""Parse stage: PDF bytes -> IR Document with an honest ParseReport.

Deterministic end to end (no LLM, no resolution — those are separate stages).
"""

from app.config import Settings
from app.ir.models import Document
from app.parser.completeness import run_completeness_checks
from app.parser.grobid import process_fulltext
from app.parser.tei_mapper import map_tei_to_document

LOW_CONFIDENCE_THRESHOLD = 0.67  # below = flagged for the (stretch) LLM validation stage


async def parse_pdf(pdf_bytes: bytes, filename: str, settings: Settings) -> Document:
    tei = await process_fulltext(pdf_bytes, filename, settings.grobid_url)
    doc = map_tei_to_document(tei, filename)

    warnings, suspected = run_completeness_checks(doc)
    report = doc.parse_report
    report.warnings.extend(warnings)
    report.suspected_missing.extend(suspected)
    report.unparseable_refs = [
        r.id for r in doc.references if r.parse_status == "unparseable"
    ]
    report.low_confidence_items = [
        r.id
        for r in doc.references
        if r.parse_status == "parsed" and r.parse_confidence < LOW_CONFIDENCE_THRESHOLD
    ]
    parsed = [r for r in doc.references if r.parse_status == "parsed"]
    report.overall_confidence = (
        sum(r.parse_confidence for r in parsed) / len(parsed) if parsed else 0.0
    )
    return doc

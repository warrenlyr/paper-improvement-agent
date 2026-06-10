"""Parse a real PDF through the parse pipeline and print a summary.

Requires GROBID running: docker compose up -d grobid
Usage, from backend/:
    PYTHONPATH=. uv run python scripts/parse_pdf.py /path/to/paper.pdf [--style ieee]
"""

import argparse
import asyncio
import pathlib

from app.config import Settings
from app.ir.validate import validate_document
from app.parser.pipeline import parse_pdf
from app.references.render import render_document


async def main() -> None:
    ap = argparse.ArgumentParser(description="Parse a PDF into the IR and print a summary.")
    ap.add_argument("pdf", type=pathlib.Path)
    ap.add_argument("--style", default="ieee", help="CSL style for rendering (ieee, apa, ...)")
    args = ap.parse_args()

    doc = await parse_pdf(args.pdf.read_bytes(), args.pdf.name, Settings())

    meta = doc.metadata
    print(f"title:    {meta.title}")
    print(f"authors:  {', '.join(meta.authors)}")
    print(f"doi:      {meta.doi or '-'}")
    abstract = meta.abstract[:200] + ("…" if len(meta.abstract) > 200 else "")
    print(f"abstract: {abstract}")
    print()
    blocks = sum(len(s.blocks) for s in doc.sections)
    print(
        f"sections: {len(doc.sections)} | blocks: {blocks} | "
        f"references: {len(doc.references)} | in-text citations: {len(doc.citations)}"
    )
    print(f"IR consistency violations: {validate_document(doc) or 'none'}")

    report = doc.parse_report
    print()
    print(f"ParseReport — overall confidence {report.overall_confidence:.2f}")
    print(f"  unparseable refs:    {len(report.unparseable_refs)} {report.unparseable_refs}")
    print(f"  low-confidence refs: {len(report.low_confidence_items)} {report.low_confidence_items}")
    print(f"  suspected missing:   {len(report.suspected_missing)}")
    for item in report.suspected_missing[:5]:
        print(f"    - {item}")
    print(f"  warnings:            {len(report.warnings)}")
    for warning in report.warnings[:5]:
        print(f"    - {warning}")

    print()
    print("--- sections ---")
    for section in doc.sections:
        print(f"  {section.id}: {section.heading or '(no heading)'} ({len(section.blocks)} blocks)")

    view = render_document(doc, args.style)
    print()
    print(f"--- bibliography ({args.style}, cited entries) ---")
    for entry in view.bibliography[:10]:
        print(f"  {entry}")
    if len(view.bibliography) > 10:
        print(f"  … and {len(view.bibliography) - 10} more")


if __name__ == "__main__":
    asyncio.run(main())

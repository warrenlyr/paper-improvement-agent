"""Rendering CSL-JSON references through citeproc-py.

Owns everything style-related: in-text labels and the formatted bibliography.
Labels are recomputed from document order on every render, so inserting a
citation renumbers automatically (SYSTEM_DESIGN §5.1). Citations are never
formatted by hand — that is the CSL mandate.
"""

import re

from citeproc import (
    Citation,
    CitationItem,
    CitationStylesBibliography,
    CitationStylesStyle,
    formatter,
)
from citeproc.source.json import CiteProcJSON
from pydantic import BaseModel

from app.ir.models import Document
from app.ir.validate import validate_document

# The styles the product offers. citeproc-py-styles ships thousands, but only
# these are exercised by tests and the UI picker; anything else 400s honestly.
SUPPORTED_STYLES = ("ieee", "apa", "vancouver")


class RenderedView(BaseModel):
    labels: dict[str, str]  # anchor id -> in-text label, e.g. "[1]" or "(Hopper, 2019)"
    bibliography: list[str]  # formatted entries, citeproc order


class UnknownReferenceError(Exception):
    pass


class InconsistentDocumentError(Exception):
    pass


def render_document(doc: Document, style_name: str) -> RenderedView:
    # Rendering an inconsistent IR would silently produce holes in labels/bibliography.
    violations = validate_document(doc)
    if violations:
        raise InconsistentDocumentError(
            "refusing to render an inconsistent document: " + "; ".join(violations)
        )

    csl_items = []
    for ref in doc.references:
        # A parsed-but-title-less CSL item (e.g. GROBID read "TensorFlow" as a
        # bare author) renders as a fabricated-looking fragment. Fall back to
        # the raw string — the same honest path unparseable refs take. Other
        # CSL fields are dropped — citeproc renders garbage without a title
        # regardless.
        if ref.parse_status == "parsed" and ref.csl.get("title"):
            item = dict(ref.csl)
        else:
            item = {"title": ref.raw_string}
        item["id"] = ref.id
        item.setdefault("type", "article-journal")
        csl_items.append(item)

    source = CiteProcJSON(csl_items)
    # CitationStylesStyle resolves style names via citeproc_styles automatically.
    style = CitationStylesStyle(style_name, validate=False)
    bibliography = CitationStylesBibliography(style, source, formatter.plain)

    per_anchor: list[tuple[str, Citation]] = []
    for anchor in _anchors_in_document_order(doc):
        citation = Citation([CitationItem(rid) for rid in anchor.reference_ids])
        bibliography.register(citation)
        per_anchor.append((anchor.id, citation))

    # citeproc-py 0.9.3: numeric styles (e.g. IEEE) return an empty string from
    # cite() because the citation layout Group raises VariableError when the
    # citation-locator variable is absent.  The citation NUMBER itself is still
    # correctly computed by citeproc from document-order registration
    # (item.number = bibliography.keys.index(key) + 1).  Fall back to that
    # citeproc-derived number rather than producing a blank label.
    def _label(citation: Citation) -> str:
        rendered = str(bibliography.cite(citation, _raise_unknown))
        if rendered:
            return rendered
        # Fallback: synthesise from citeproc's own citation-number values.
        numbers = [str(ci.number) for ci in citation.cites]
        return "[" + ", ".join(numbers) + "]"

    labels = {anchor_id: _label(citation) for anchor_id, citation in per_anchor}
    # Display-only spacing fix: citeproc-py's plain formatter omits the space after
    # a leading "[n]" (IEEE-style). The number itself is still citeproc's.
    entries = [
        re.sub(r"^(\[\d+\])(?=\S)", r"\1 ", str(item))
        for item in bibliography.bibliography()
    ]
    return RenderedView(labels=labels, bibliography=entries)


def _anchors_in_document_order(doc: Document):
    anchors = {c.id: c for c in doc.citations}
    for section in doc.sections:
        for block in section.blocks:
            for node in block.content:
                if node.kind == "citation" and node.citation_id in anchors:
                    yield anchors[node.citation_id]


def _raise_unknown(citation_item):
    raise UnknownReferenceError(
        f"citation refers to unknown reference {citation_item.key!r}"
    )

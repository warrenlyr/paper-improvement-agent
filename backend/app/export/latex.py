"""IR -> LaTeX export (spec §1 mechanics; decision 2026-06-10: every reference
ships, cited or not).

Body: \\cite{ref-id} markers at the CitationNodes. Bibliography: a
thebibliography whose \\bibitem entries are citeproc-formatted strings in
citeproc order; uncited references are appended AFTER all cited ones via
synthetic trailing anchors, so cited numbering is unchanged and LaTeX's
\\bibitem auto-numbering matches citeproc's. citeproc numeric styles embed
their own "[1] "/"1. " prefixes in entry text — stripped here because
\\bibitem prints the number itself.
"""

import re

from app.ir.models import Block, CitationNode, Document, InTextCitation, Section
from app.references.render import render_document

_ESCAPES = {
    "\\": "\\textbackslash{}",
    "&": "\\&",
    "%": "\\%",
    "$": "\\$",
    "#": "\\#",
    "_": "\\_",
    "{": "\\{",
    "}": "\\}",
    "~": "\\textasciitilde{}",
    "^": "\\textasciicircum{}",
}
_ESCAPE_RE = re.compile("|".join(re.escape(k) for k in _ESCAPES))
_NUMERIC_PREFIX = re.compile(r"^(\[\d+\]|\d+\.)\s*")

HEADER_NOTE = (
    "% Exported by Paper Improvement Agent.\n"
    "% Scope: text and citations only — figures, tables, and display equations\n"
    "% are not exported (parsing scope, see README known limitations).\n"
)


def _escape(text: str) -> str:
    return _ESCAPE_RE.sub(lambda m: _ESCAPES[m.group(0)], text)


def _anchors_in_document_order(doc: Document) -> list[InTextCitation]:
    anchors = {c.id: c for c in doc.citations}
    out = []
    for section in doc.sections:
        for block in section.blocks:
            for node in block.content:
                if node.kind == "citation" and node.citation_id in anchors:
                    out.append(anchors[node.citation_id])
    return out


def _bibliography_for_all_refs(doc: Document, style: str) -> tuple[list[str], list[str]]:
    """Returns (ordered ref ids, formatted entries) covering EVERY reference.

    Uncited refs get synthetic anchors in a trailing scratch block (never
    exported as prose), so citeproc emits one consistently-ordered bibliography.
    sec-abstract is first in document order, so a citation added to the abstract
    becomes anchor #1 and renumbers the bibliography (first-occurrence ordering).
    """
    cited = {rid for c in doc.citations for rid in c.reference_ids}
    scratch = doc.model_copy(deep=True)
    extra_nodes = []
    for i, ref in enumerate(doc.references):
        if ref.id in cited:
            continue
        cid = f"cit-export-{i}"
        scratch.citations.append(
            InTextCitation(id=cid, reference_ids=[ref.id],
                           block_id="sec-export/p-1", context_sentence="")
        )
        extra_nodes.append(CitationNode(citation_id=cid))
    if extra_nodes:
        scratch.sections.append(
            Section(id="sec-export", heading="", blocks=[
                Block(id="sec-export/p-1", content=extra_nodes)
            ])
        )
    rendered = render_document(scratch, style)
    order: list[str] = []
    seen: set[str] = set()
    for anchor in _anchors_in_document_order(scratch):
        for rid in anchor.reference_ids:
            if rid not in seen:
                seen.add(rid)
                order.append(rid)
    entries = [_NUMERIC_PREFIX.sub("", e) for e in rendered.bibliography]
    return order, entries


def _block_line(block: Block, anchors: dict[str, InTextCitation]) -> str:
    parts = []
    for node in block.content:
        if node.kind == "text":
            parts.append(_escape(node.text))
        else:
            anchor = anchors.get(node.citation_id)
            keys = ",".join(anchor.reference_ids) if anchor else ""
            parts.append(f"\\cite{{{keys}}}")
    return "".join(parts)


def export_latex(doc: Document, style: str = "ieee") -> str:
    anchors = {c.id: c for c in doc.citations}
    abstract_section = next((s for s in doc.sections if s.id == "sec-abstract"), None)
    lines = [
        HEADER_NOTE,
        "\\documentclass{article}",
        f"\\title{{{_escape(doc.metadata.title)}}}",
        f"\\author{{{_escape(', '.join(doc.metadata.authors))}}}",
        "\\begin{document}",
        "\\maketitle",
    ]
    if abstract_section is not None:
        lines.append("\\begin{abstract}")
        for block in abstract_section.blocks:
            lines.append(_block_line(block, anchors))
        lines.append("\\end{abstract}")
    elif doc.metadata.abstract:
        lines += ["\\begin{abstract}", _escape(doc.metadata.abstract), "\\end{abstract}"]
    for section in doc.sections:
        if section.id == "sec-abstract":  # exported above as the abstract env
            continue
        lines.append(f"\\section{{{_escape(section.heading)}}}")
        for block in section.blocks:
            lines.append(_block_line(block, anchors))
            lines.append("")
    order, entries = _bibliography_for_all_refs(doc, style)
    lines.append(f"\\begin{{thebibliography}}{{{len(order)}}}")
    for rid, entry in zip(order, entries):
        lines.append(f"\\bibitem{{{rid}}} {_escape(entry)}")
    lines.append("\\end{thebibliography}")
    lines.append("\\end{document}")
    return "\n".join(lines)

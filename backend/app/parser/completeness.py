"""Deterministic completeness checks (SYSTEM_DESIGN §3.1).

We cannot prove the parse is complete; we detect inconsistencies and surface
them in the ParseReport instead of claiming a clean parse.
"""

import re

from app.ir.models import Document, TextRun

# Accepted false positive: math intervals like "[0, 1]" match — indistinguishable
# from citation markers without semantic context; these are suspicions, not verdicts.
NUMERIC_MARKER = re.compile(r"\[(\d{1,3}(?:\s*[,;–-]\s*\d{1,3})*)\]")
# Semicolon-separated multi-cites like "(A et al., 2020a; B, 2021)" are NOT matched
# (neither segment) — known heuristic limitation.
AUTHOR_YEAR_MARKER = re.compile(
    r"\(\s*[A-Z][\w''-]+"  # leading author surname
    r"(?:\s+et\s+al\.?|\s+(?:and|&)\s+[A-Z][\w''-]+)?"  # 'et al.' / second author
    r",?\s+(?:19|20)\d{2}[a-z]?\s*\)"  # year
)


def run_completeness_checks(doc: Document) -> tuple[list[str], list[str]]:
    """Returns (warnings, suspected_missing) for the ParseReport."""
    warnings = _check_uncited_references(doc)
    suspected = _check_marker_overflow(doc) + _check_untagged_markers(doc)
    return warnings, suspected


def _plain_text_runs(doc: Document):
    for section in doc.sections:
        for block in section.blocks:
            for node in block.content:
                if isinstance(node, TextRun):
                    yield block.id, node.text


def _check_uncited_references(doc: Document) -> list[str]:
    cited = {rid for c in doc.citations for rid in c.reference_ids}
    return [
        f"reference {r.id} appears in the bibliography but is never cited in the body"
        for r in doc.references
        if r.id not in cited
    ]


def _check_marker_overflow(doc: Document) -> list[str]:
    n_refs = len(doc.references)
    out = []
    for block_id, text in _plain_text_runs(doc):
        for match in NUMERIC_MARKER.finditer(text):
            for number in (int(x) for x in re.findall(r"\d{1,3}", match.group(1))):
                if number > n_refs:
                    out.append(
                        f"{block_id}: body cites [{number}] but the "
                        f"reference list has {n_refs} entries"
                    )
    return out


def _check_untagged_markers(doc: Document) -> list[str]:
    out = []
    for block_id, text in _plain_text_runs(doc):
        for pattern in (NUMERIC_MARKER, AUTHOR_YEAR_MARKER):
            for match in pattern.finditer(text):
                out.append(
                    f"{block_id}: possible citation marker {match.group(0)!r} "
                    "was not linked to any reference"
                )
    return out

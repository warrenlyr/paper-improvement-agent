"""Diff view model: per-affected-block before/after text with citation labels
inline, plus the citation-set diff (SYSTEM_DESIGN §4.5). Built fresh from the
two documents — never stored pre-rendered."""

from app.edit.models import EditOp
from app.ir.models import Document
from app.references.render import render_document


def _block_text_with_labels(doc: Document, block_id: str, labels: dict[str, str]) -> str:
    for section in doc.sections:
        for block in section.blocks:
            if block.id != block_id:
                continue
            parts = []
            for node in block.content:
                if node.kind == "text":
                    parts.append(node.text)
                else:
                    parts.append(labels.get(node.citation_id, "[?]"))
            return "".join(parts)
    return ""


def _citation_labels(doc: Document, block_id: str) -> dict[str, str]:
    """citation_id -> source title(s) for citations anchored in this block."""
    refs = {r.id: r for r in doc.references}
    out = {}
    for anchor in doc.citations:
        if anchor.block_id != block_id:
            continue
        names = []
        for rid in anchor.reference_ids:
            ref = refs.get(rid)
            if ref is None:
                continue
            title = ref.csl.get("title") or ref.raw_string
            names.append(title[:80])
        out[anchor.id] = "; ".join(names)
    return out


def build_diff(
    before: Document, after: Document, ops: list[EditOp], style: str
) -> list[dict]:
    before_render = render_document(before, style)
    after_render = render_document(after, style)
    diff = []
    seen: set[str] = set()
    for op in ops:
        block_id = op.block_id or ""
        if op.type == "insert_text":
            # inserted blocks get ids at apply time; show them as additions
            new_ids = {b.id for s in after.sections for b in s.blocks} - {
                b.id for s in before.sections for b in s.blocks
            }
            for nid in sorted(new_ids):
                diff.append({
                    "block_id": nid,
                    "before_text": "",
                    "after_text": _block_text_with_labels(after, nid, after_render.labels),
                    "citations_added": list(_citation_labels(after, nid).values()),
                    "citations_removed": [],
                })
            continue
        if block_id in seen:
            continue
        seen.add(block_id)
        before_cits = _citation_labels(before, block_id)
        after_cits = _citation_labels(after, block_id)
        diff.append({
            "block_id": block_id,
            "before_text": _block_text_with_labels(before, block_id, before_render.labels),
            "after_text": _block_text_with_labels(after, block_id, after_render.labels),
            "citations_added": [v for k, v in after_cits.items() if k not in before_cits],
            "citations_removed": [v for k, v in before_cits.items() if k not in after_cits],
        })
    return diff

"""Apply EditOps to the IR — pure function, returns a new Document.

Used twice: to build the proposed-after document for the diff/validator, and
again at approval time. Splice semantics (SYSTEM_DESIGN §4.4): citations are
nodes, so insert/delete moves nodes — no offset arithmetic anywhere.
"""

import re

from app.edit.models import AnchorFate, EditOp, EditOpType
from app.external.models import Work
from app.ir.models import (
    Block,
    CitationNode,
    Document,
    InTextCitation,
    Reference,
    Resolution,
    ResolutionStatus,
    TextRun,
)


def apply_ops(doc: Document, ops: list[EditOp]) -> Document:
    out = doc.model_copy(deep=True)
    for op in ops:
        _APPLIERS[op.type](out, op)
    return out


def _next_id(prefix: str, existing: list[str]) -> str:
    nums = [int(m.group(1)) for s in existing if (m := re.fullmatch(rf"{prefix}-(\d+)", s))]
    return f"{prefix}-{max(nums, default=0) + 1}"


def _find_block(doc: Document, block_id: str) -> Block:
    for section in doc.sections:
        for block in section.blocks:
            if block.id == block_id:
                return block
    raise KeyError(f"no block {block_id!r}")


def _ensure_reference(doc: Document, work: Work) -> Reference:
    """Reuse the reference already resolved to this work, else mint one from it."""
    for ref in doc.references:
        if ref.resolution.matched_id == work.external_id:
            return ref
    ref = Reference(
        id=_next_id("ref", [r.id for r in doc.references]),
        raw_string=work.title,
        csl=dict(work.csl) or {"title": work.title},
        parse_confidence=1.0,
        resolution=Resolution(
            status=ResolutionStatus.RESOLVED,
            source=work.source,
            matched_id=work.external_id,
            url=work.url,
            match_confidence=1.0,
        ),
    )
    doc.references.append(ref)
    return ref


def _new_anchor(doc: Document, ref: Reference, block_id: str, context: str) -> InTextCitation:
    anchor = InTextCitation(
        id=_next_id("cit", [c.id for c in doc.citations]),
        reference_ids=[ref.id],
        block_id=block_id,
        context_sentence=context,
    )
    doc.citations.append(anchor)
    return anchor


def _apply_add_citation(doc: Document, op: EditOp) -> None:
    block = _find_block(doc, op.block_id)
    ref = _ensure_reference(doc, op.work)
    context = "".join(n.text for n in block.content if n.kind == "text")[:200]
    anchor = _new_anchor(doc, ref, block.id, context)
    block.content.append(CitationNode(citation_id=anchor.id))


def _next_block_id(section) -> str:
    nums = [
        int(m.group(1))
        for b in section.blocks
        if (m := re.search(r"/p-(\d+)$", b.id))
    ]
    return f"{section.id}/p-{max(nums, default=0) + 1}"


def _apply_insert_text(doc: Document, op: EditOp) -> None:
    section = next((s for s in doc.sections if s.id == op.section_id), None)
    if section is None:
        raise KeyError(f"no section {op.section_id!r}")
    block_id = _next_block_id(section)
    block = Block(id=block_id, content=[TextRun(text=op.text or "")])
    if op.work is not None:
        ref = _ensure_reference(doc, op.work)
        anchor = _new_anchor(doc, ref, block_id, (op.text or "")[:200])
        block.content.append(CitationNode(citation_id=anchor.id))
    index = len(section.blocks)
    if op.after_block_id is not None:
        index = next(
            (i + 1 for i, b in enumerate(section.blocks) if b.id == op.after_block_id), index
        )
    section.blocks.insert(index, block)


def _apply_rewrite_block(doc: Document, op: EditOp) -> None:
    block = _find_block(doc, op.block_id)
    block_cits = {n.citation_id for n in block.content if n.kind == "citation"}
    block.content = list(op.new_content or [])
    removed = {
        cid
        for cid, fate in op.anchor_map.items()
        if fate == AnchorFate.REMOVED and cid in block_cits
    }
    doc.citations = [c for c in doc.citations if c.id not in removed]


def _apply_remove_block(doc: Document, op: EditOp) -> None:
    for section in doc.sections:
        for i, block in enumerate(section.blocks):
            if block.id == op.block_id:
                block_cits = {n.citation_id for n in block.content if n.kind == "citation"}
                section.blocks.pop(i)
                removed = {
                    cid
                    for cid, fate in op.anchor_map.items()
                    if fate == AnchorFate.REMOVED and cid in block_cits
                }
                doc.citations = [c for c in doc.citations if c.id not in removed]
                return
    raise KeyError(f"no block {op.block_id!r}")


_APPLIERS = {
    EditOpType.ADD_CITATION: _apply_add_citation,
    EditOpType.INSERT_TEXT: _apply_insert_text,
    EditOpType.REWRITE_BLOCK: _apply_rewrite_block,
    EditOpType.REMOVE_BLOCK: _apply_remove_block,
}

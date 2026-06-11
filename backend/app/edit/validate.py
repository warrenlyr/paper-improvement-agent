"""Citation-preservation validator (SYSTEM_DESIGN §5) — non-negotiable #2.

Diffs the citation set before/after a proposed change and enforces:
1. No citation disappears unless its op declared it removed.
2. Every surviving citation is still attached (a CitationNode in some block,
   an anchor in the registry, references that exist).
3. Every ADDED citation points at a reference resolved to a real external
   record — fabricated sources are structurally impossible to sneak in.
4. The resulting document passes the IR consistency validator.

Deterministic code, no LLM anywhere near it.
"""

from app.edit.models import AnchorFate, EditOp
from app.ir.models import Document, ResolutionStatus
from app.ir.validate import validate_document


def _node_locations(doc: Document) -> dict[str, str]:
    """citation_id -> block_id for every CitationNode actually in the body."""
    out: dict[str, str] = {}
    for section in doc.sections:
        for block in section.blocks:
            for node in block.content:
                if node.kind == "citation":
                    out[node.citation_id] = block.id
    return out


def validate_change(before: Document, after: Document, ops: list[EditOp]) -> list[str]:
    violations: list[str] = []
    declared_removed = {
        cid for op in ops for cid, fate in op.anchor_map.items() if fate == AnchorFate.REMOVED
    }
    before_nodes = _node_locations(before)
    after_nodes = _node_locations(after)
    after_refs = {r.id: r for r in after.references}
    after_anchors = {c.id: c for c in after.citations}

    # 1. no silent drops
    for cid in before_nodes:
        if cid not in after_nodes and cid not in declared_removed:
            violations.append(f"citation {cid} was dropped without being declared removed")

    # 2. declared-removed must actually be gone (an op that lies is also a bug)
    for cid in declared_removed:
        if cid in after_nodes:
            violations.append(f"citation {cid} declared removed but still present")

    # 3. every node in the body has a registry anchor; every anchor's refs exist
    for cid, block_id in after_nodes.items():
        anchor = after_anchors.get(cid)
        if anchor is None:
            violations.append(f"citation node {cid} in {block_id} has no registry anchor")
            continue
        for rid in anchor.reference_ids:
            if rid not in after_refs:
                violations.append(f"citation {cid} points at missing reference {rid}")

    # 4. added citations must be grounded in a RESOLVED reference
    for cid in after_nodes:
        if cid in before_nodes:
            continue
        anchor = after_anchors.get(cid)
        if anchor is None:
            continue  # already reported above
        for rid in anchor.reference_ids:
            ref = after_refs.get(rid)
            if ref is not None and ref.resolution.status != ResolutionStatus.RESOLVED:
                violations.append(
                    f"added citation {cid} points at {rid}, which is not resolved to a "
                    "real external record — rejected as potentially fabricated"
                )

    # 5. whole-document consistency
    violations.extend(validate_document(after))
    return violations

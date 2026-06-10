"""IR consistency validator.

Enforces SYSTEM_DESIGN §2 invariants: every CitationNode has an anchor, every
anchor has exactly one node in the block it claims, and every anchor points at
real references. Returns human-readable violations; empty list = consistent.
"""

from app.ir.models import Block, CitationNode, Document


def validate_document(doc: Document) -> list[str]:
    violations: list[str] = []

    anchors = {c.id: c for c in doc.citations}
    reference_ids = {r.id for r in doc.references}
    blocks: dict[str, Block] = {b.id: b for s in doc.sections for b in s.blocks}

    node_locations: dict[str, str] = {}
    for block in blocks.values():
        for node in block.content:
            if not isinstance(node, CitationNode):
                continue
            if node.citation_id in node_locations:
                violations.append(
                    f"citation node {node.citation_id} appears in more than one place"
                )
                continue
            node_locations[node.citation_id] = block.id
            if node.citation_id not in anchors:
                violations.append(
                    f"block {block.id} has citation node {node.citation_id} "
                    "with no anchor in citations[]"
                )

    for anchor in doc.citations:
        if anchor.id not in node_locations:
            violations.append(f"anchor {anchor.id} has no citation node in any block")
        elif anchor.block_id != node_locations[anchor.id]:
            violations.append(
                f"anchor {anchor.id} claims block {anchor.block_id} but its node "
                f"is in block {node_locations[anchor.id]}"
            )
        if anchor.block_id not in blocks:
            violations.append(
                f"anchor {anchor.id} points at unknown block {anchor.block_id}"
            )
        for ref_id in anchor.reference_ids:
            if ref_id not in reference_ids:
                violations.append(
                    f"anchor {anchor.id} points at unknown reference {ref_id}"
                )

    return violations

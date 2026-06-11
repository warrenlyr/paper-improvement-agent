from app.edit.apply import apply_ops
from app.edit.models import AnchorFate, EditOp, EditOpType
from app.edit.validate import validate_change
from app.external.models import SearchMethod, Work
from app.ir.models import (
    Block, CitationNode, Document, DocumentMetadata, ExternalSource,
    InTextCitation, Reference, Resolution, ResolutionStatus, Section, TextRun,
)


def make_doc():
    return Document(
        metadata=DocumentMetadata(title="P"),
        sections=[Section(id="sec-1", heading="Intro", blocks=[Block(
            id="sec-1/p-1",
            content=[TextRun(text="Cited claim "), CitationNode(citation_id="cit-1"),
                     TextRun(text=". More text.")],
        )])],
        references=[Reference(id="ref-1", raw_string="raw", csl={"title": "T"},
                              resolution=Resolution(status=ResolutionStatus.RESOLVED,
                                                    source=ExternalSource.OPENALEX,
                                                    matched_id="W1", url="https://x/w1",
                                                    match_confidence=0.9))],
        citations=[InTextCitation(id="cit-1", reference_ids=["ref-1"],
                                  block_id="sec-1/p-1", context_sentence="Cited claim")],
    )


def make_work(external_id="W9"):
    return Work(external_id=external_id, source=ExternalSource.OPENALEX,
                title="New source", year=2020, url="https://x/w9",
                csl={"title": "New source"}, method=SearchMethod.KEYWORD)


def run(doc, ops):
    after = apply_ops(doc, ops)
    return validate_change(doc, after, ops)


def test_valid_add_citation_accepted():
    assert run(make_doc(), [EditOp(type=EditOpType.ADD_CITATION,
                                   block_id="sec-1/p-1", work=make_work())]) == []


def test_silent_drop_rejected():
    # rewrite that loses cit-1 without declaring it removed
    op = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                new_content=[TextRun(text="gone")], anchor_map={})
    violations = run(make_doc(), [op])
    assert any("cit-1" in v and "drop" in v.lower() for v in violations)


def test_declared_removal_accepted():
    op = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                new_content=[TextRun(text="gone")],
                anchor_map={"cit-1": AnchorFate.REMOVED})
    assert run(make_doc(), [op]) == []


def test_kept_but_missing_from_content_rejected():
    # anchor_map says kept, but the node isn't in new_content -> detachment
    op = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                new_content=[TextRun(text="text only")],
                anchor_map={"cit-1": AnchorFate.KEPT})
    violations = run(make_doc(), [op])
    assert violations != []


def test_fabricated_source_rejected():
    # a rewrite that smuggles in a citation to a reference that doesn't exist
    op = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                new_content=[TextRun(text="x "), CitationNode(citation_id="cit-1"),
                             CitationNode(citation_id="cit-99")],
                anchor_map={"cit-1": AnchorFate.KEPT})
    violations = run(make_doc(), [op])
    assert any("cit-99" in v for v in violations)


def test_added_citation_to_unresolved_reference_rejected():
    doc = make_doc()
    doc.references.append(Reference(id="ref-9", raw_string="mystery", csl={},
                                    resolution=Resolution(status=ResolutionStatus.UNRESOLVED)))
    after = apply_ops(doc, [])
    # simulate a hand-built op wiring a new anchor to the unresolved ref
    after.citations.append(InTextCitation(id="cit-2", reference_ids=["ref-9"],
                                          block_id="sec-1/p-1", context_sentence="x"))
    after.sections[0].blocks[0].content.append(CitationNode(citation_id="cit-2"))
    violations = validate_change(doc, after, [])
    assert any("ref-9" in v and "resolved" in v.lower() for v in violations)


def test_remove_block_with_declared_anchors_accepted():
    op = EditOp(type=EditOpType.REMOVE_BLOCK, block_id="sec-1/p-1",
                anchor_map={"cit-1": AnchorFate.REMOVED})
    assert run(make_doc(), [op]) == []


def test_remove_block_without_declaration_rejected():
    op = EditOp(type=EditOpType.REMOVE_BLOCK, block_id="sec-1/p-1", anchor_map={})
    assert run(make_doc(), [op]) != []


def test_valid_splice_insert_accepted():
    op = EditOp(type=EditOpType.INSERT_TEXT, section_id="sec-1",
                text="New sentence.", work=make_work())
    assert run(make_doc(), [op]) == []


def make_two_block_doc():
    doc = make_doc()
    doc.sections[0].blocks.append(Block(
        id="sec-1/p-2",
        content=[TextRun(text="Second claim "), CitationNode(citation_id="cit-2")],
    ))
    doc.citations.append(InTextCitation(id="cit-2", reference_ids=["ref-1"],
                                        block_id="sec-1/p-2",
                                        context_sentence="Second claim"))
    return doc


def test_cross_block_removed_declaration_cannot_delete_other_blocks_anchor():
    # a stray REMOVED entry for a citation in ANOTHER block must not delete
    # that block's anchor mid-apply; the validator then surfaces the lie
    doc = make_two_block_doc()
    op = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                new_content=[TextRun(text="Re "), CitationNode(citation_id="cit-1")],
                anchor_map={"cit-1": AnchorFate.KEPT, "cit-2": AnchorFate.REMOVED})
    out = apply_ops(doc, [op])
    assert "cit-2" in [c.id for c in out.citations]      # applier did not corrupt
    violations = validate_change(doc, out, [op])
    assert any("cit-2" in v for v in violations)         # lying declaration surfaced


def test_two_op_remove_then_reinclude_rejected():
    doc = make_two_block_doc()
    op_a = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                  new_content=[], anchor_map={"cit-1": AnchorFate.REMOVED})
    op_b = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-2",
                  new_content=[CitationNode(citation_id="cit-2"),
                               CitationNode(citation_id="cit-1")],
                  anchor_map={"cit-2": AnchorFate.KEPT})
    violations = run(doc, [op_a, op_b])
    assert violations != []
    assert any("cit-1" in v for v in violations)


def test_duplicate_citation_node_rejected():
    op = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                new_content=[CitationNode(citation_id="cit-1"),
                             CitationNode(citation_id="cit-1")],
                anchor_map={"cit-1": AnchorFate.KEPT})
    assert run(make_doc(), [op]) != []

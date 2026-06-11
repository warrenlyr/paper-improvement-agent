from app.edit.apply import apply_ops
from app.edit.models import AnchorFate, EditOp, EditOpType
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


def test_apply_returns_new_doc_original_untouched():
    doc = make_doc()
    op = EditOp(type=EditOpType.ADD_CITATION, block_id="sec-1/p-1", work=make_work())
    out = apply_ops(doc, [op])
    assert out is not doc
    assert len(doc.references) == 1 and len(out.references) == 2


def test_add_citation_creates_ref_anchor_and_node():
    out = apply_ops(make_doc(), [EditOp(type=EditOpType.ADD_CITATION,
                                        block_id="sec-1/p-1", work=make_work())])
    ref = out.references[-1]
    assert ref.id == "ref-2" and ref.resolution.status == ResolutionStatus.RESOLVED
    assert ref.resolution.matched_id == "W9" and ref.csl == {"title": "New source"}
    cit = out.citations[-1]
    assert cit.id == "cit-2" and cit.reference_ids == ["ref-2"]
    assert out.sections[0].blocks[0].content[-1].citation_id == "cit-2"


def test_add_citation_reuses_existing_reference_for_same_work():
    out = apply_ops(make_doc(), [EditOp(type=EditOpType.ADD_CITATION,
                                        block_id="sec-1/p-1", work=make_work("W1"))])
    assert len(out.references) == 1                      # ref-1 reused
    assert out.citations[-1].reference_ids == ["ref-1"]


def test_rewrite_block_replaces_content_and_drops_removed_anchor():
    op = EditOp(
        type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
        new_content=[TextRun(text="Shorter.")],
        anchor_map={"cit-1": AnchorFate.REMOVED},
    )
    out = apply_ops(make_doc(), [op])
    assert out.sections[0].blocks[0].content == [TextRun(text="Shorter.")]
    assert out.citations == []                           # removed anchor deleted


def test_rewrite_block_kept_anchor_survives():
    op = EditOp(
        type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
        new_content=[TextRun(text="Short "), CitationNode(citation_id="cit-1")],
        anchor_map={"cit-1": AnchorFate.KEPT},
    )
    out = apply_ops(make_doc(), [op])
    assert [c.id for c in out.citations] == ["cit-1"]


def test_insert_text_appends_block_with_citations():
    op = EditOp(type=EditOpType.INSERT_TEXT, section_id="sec-1",
                text="New supported sentence.", work=make_work())
    out = apply_ops(make_doc(), [op])
    blocks = out.sections[0].blocks
    assert blocks[-1].id == "sec-1/p-2"
    kinds = [n.kind for n in blocks[-1].content]
    assert kinds == ["text", "citation"]


def test_remove_block_deletes_block_and_declared_anchors():
    op = EditOp(type=EditOpType.REMOVE_BLOCK, block_id="sec-1/p-1",
                anchor_map={"cit-1": AnchorFate.REMOVED})
    out = apply_ops(make_doc(), [op])
    assert out.sections[0].blocks == [] and out.citations == []


def test_unknown_block_raises():
    import pytest
    with pytest.raises(KeyError):
        apply_ops(make_doc(), [EditOp(type=EditOpType.REMOVE_BLOCK, block_id="nope")])

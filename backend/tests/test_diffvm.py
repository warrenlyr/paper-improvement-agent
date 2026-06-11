from app.api.diffvm import build_diff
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


def test_diff_for_rewrite_shows_before_after_and_citation_changes():
    doc = make_doc()
    ops = [EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                  new_content=[TextRun(text="Short.")],
                  anchor_map={"cit-1": AnchorFate.REMOVED})]
    after = apply_ops(doc, ops)
    diff = build_diff(doc, after, ops, style="ieee")
    [d] = diff
    assert d["block_id"] == "sec-1/p-1"
    assert "Cited claim" in d["before_text"] and d["after_text"] == "Short."
    assert d["citations_removed"] and not d["citations_added"]


def test_diff_for_add_citation_lists_added_source():
    doc = make_doc()
    ops = [EditOp(type=EditOpType.ADD_CITATION, block_id="sec-1/p-1", work=make_work())]
    after = apply_ops(doc, ops)
    diff = build_diff(doc, after, ops, style="ieee")
    [d] = diff
    assert any("New source" in s for s in d["citations_added"])

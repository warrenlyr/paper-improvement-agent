from app.ir.models import CitationNode, TextRun
from app.ir.validate import validate_document
from tests.helpers import make_document


def test_consistent_document_has_no_violations():
    assert validate_document(make_document()) == []


def test_node_without_anchor_is_flagged():
    doc = make_document()
    doc.sections[0].blocks[0].content.append(CitationNode(citation_id="cit-ghost"))
    violations = validate_document(doc)
    assert any("cit-ghost" in v and "no anchor" in v for v in violations)


def test_anchor_without_node_is_flagged():
    doc = make_document()
    doc.sections[0].blocks[0].content = [TextRun(text="All citations gone.")]
    violations = validate_document(doc)
    assert any("cit-0" in v and "no citation node" in v for v in violations)


def test_anchor_block_mismatch_is_flagged():
    doc = make_document()
    doc.citations[0].block_id = "sec-9/p-9"
    violations = validate_document(doc)
    assert any("cit-0" in v for v in violations)


def test_anchor_with_unknown_reference_is_flagged():
    doc = make_document()
    doc.citations[0].reference_ids = ["ref-ghost"]
    violations = validate_document(doc)
    assert any("ref-ghost" in v for v in violations)


def test_duplicate_citation_node_is_flagged():
    doc = make_document()
    doc.sections[0].blocks[0].content.append(CitationNode(citation_id="cit-0"))
    violations = validate_document(doc)
    assert any("more than one" in v for v in violations)

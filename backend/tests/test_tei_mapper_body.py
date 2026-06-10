import pathlib

from app.ir.validate import validate_document
from app.parser.tei_mapper import map_tei_to_document

MINIMAL = (
    pathlib.Path(__file__).parent / "fixtures" / "tei" / "minimal.tei.xml"
).read_text()


def test_body_sections_and_blocks():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    [section] = doc.sections
    assert section.id == "sec-0"
    assert section.heading == "Introduction"
    [block] = section.blocks
    assert block.id == "sec-0/p-0"


def test_citation_anchor_captured_with_context():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    [anchor] = doc.citations
    assert anchor.id == "cit-0"
    assert anchor.reference_ids == ["ref-0"]
    assert anchor.block_id == "sec-0/p-0"
    assert anchor.context_sentence == "Prior work exists [1]."


def test_block_content_is_ordered_inline_nodes():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    block = doc.sections[0].blocks[0]
    text = "".join(n.text if n.kind == "text" else "[CIT]" for n in block.content)
    assert text == "Prior work exists [CIT]. We extend it."


def test_mapped_document_is_consistent():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    assert validate_document(doc) == []


def test_marker_with_unknown_target_stays_as_text_with_warning():
    broken = MINIMAL.replace('target="#b0"', 'target="#b99"')
    doc = map_tei_to_document(broken, "tiny.pdf")
    assert doc.citations == []
    block = doc.sections[0].blocks[0]
    text = "".join(n.text for n in block.content if n.kind == "text")
    assert "[1]" in text  # the literal marker text is preserved
    assert any("[1]" in w and "no matching reference" in w for w in doc.parse_report.warnings)


def test_marker_outside_body_prose_is_warned_not_lost():
    with_footnote = MINIMAL.replace(
        "</body>",
        '<note place="foot">See also <ref type="bibr" target="#b0">[1]</ref>.</note></body>',
    )
    doc = map_tei_to_document(with_footnote, "tiny.pdf")
    assert len(doc.citations) == 1  # only the body anchor
    assert any("outside the mapped body prose" in w for w in doc.parse_report.warnings)

import pytest

from app.ir.models import CitationNode, InTextCitation, Reference, TextRun
from app.references.render import InconsistentDocumentError, render_document
from tests.helpers import make_document, make_reference


def _doc_with_two_citations():
    doc = make_document()
    doc.references.append(
        make_reference("ref-1", title="Newer Work", author_family="Lovelace", year=2021)
    )
    doc.citations.append(
        InTextCitation(
            id="cit-1",
            reference_ids=["ref-1"],
            block_id="sec-0/p-0",
            context_sentence="We extend it [2].",
        )
    )
    doc.sections[0].blocks[0].content += [
        TextRun(text=" We extend it "),
        CitationNode(citation_id="cit-1"),
        TextRun(text="."),
    ]
    return doc


def test_ieee_labels_are_numbered_in_document_order():
    view = render_document(_doc_with_two_citations(), "ieee")
    assert "1" in view.labels["cit-0"]
    assert "2" in view.labels["cit-1"]


def test_inserting_a_citation_renumbers_later_ones():
    doc = _doc_with_two_citations()
    doc.references.append(
        make_reference("ref-2", title="Oldest Work", author_family="Babbage", year=1843)
    )
    doc.citations.append(
        InTextCitation(
            id="cit-2",
            reference_ids=["ref-2"],
            block_id="sec-0/p-0",
            context_sentence="Earliest result.",
        )
    )
    # splice the new citation at the very front of the block
    doc.sections[0].blocks[0].content.insert(0, CitationNode(citation_id="cit-2"))
    view = render_document(doc, "ieee")
    assert "1" in view.labels["cit-2"]
    assert "2" in view.labels["cit-0"]
    assert "3" in view.labels["cit-1"]


def test_apa_labels_use_author_year():
    view = render_document(make_document(), "apa")
    assert "Hopper" in view.labels["cit-0"]
    assert "2019" in view.labels["cit-0"]


def test_bibliography_lists_every_cited_reference():
    view = render_document(_doc_with_two_citations(), "ieee")
    assert len(view.bibliography) == 2


def test_unparseable_reference_falls_back_to_raw_string():
    doc = make_document()
    doc.references[0].parse_status = "unparseable"
    doc.references[0].csl = {}
    view = render_document(doc, "ieee")
    assert any("Hopper" in entry for entry in view.bibliography)


def test_rendering_inconsistent_document_raises():
    doc = make_document()
    doc.sections[0].blocks[0].content = [TextRun(text="All citations gone.")]
    with pytest.raises(InconsistentDocumentError):
        render_document(doc, "ieee")


def test_ieee_bibliography_entry_has_space_after_number():
    view = render_document(make_document(), "ieee")
    assert view.bibliography[0].startswith("[1] ")


def test_titleless_csl_renders_raw_string_not_fragment():
    """GROBID sometimes parses a software ref ("TensorFlow, Available online: …")
    as a bare author with no title. Rendering that CSL yields garbage like
    ". Tensorflow, ." — the raw string must be used instead."""
    doc = make_document()
    doc.references.append(
        Reference(
            id="ref-1",
            raw_string="TensorFlow, Available online: https://www.tensorflow.org.",
            csl={"type": "article-journal",
                 "author": [{"family": "Tensorflow", "given": ""}]},
            parse_confidence=0.33,
            parse_status="parsed",
        )
    )
    doc.citations.append(
        InTextCitation(id="cit-1", reference_ids=["ref-1"],
                       block_id="sec-0/p-0", context_sentence="x")
    )
    doc.sections[0].blocks[0].content.append(CitationNode(citation_id="cit-1"))
    view = render_document(doc, "ieee")
    assert any(doc.references[1].raw_string in entry for entry in view.bibliography)
    assert not any(". Tensorflow, ." in entry for entry in view.bibliography)

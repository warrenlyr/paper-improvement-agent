from app.api.viewmodel import build_view
from app.ir.models import Block, Section, TextRun
from tests.helpers import make_document


def test_metadata_abstract_passes_through_without_section():
    doc = make_document()
    doc.metadata.abstract = "Snapshot."
    assert build_view(doc, "ieee").abstract == "Snapshot."


def test_abstract_blanked_when_section_exists():
    """When sec-abstract exists the body renders it; the metadata copy is
    blanked so the UI doesn't show the abstract twice."""
    doc = make_document()
    doc.metadata.abstract = "Snapshot."
    doc.sections.insert(
        0,
        Section(id="sec-abstract", heading="Abstract", blocks=[
            Block(id="sec-abstract/p-0", content=[TextRun(text="Snapshot.")]),
        ]),
    )
    vm = build_view(doc, "ieee")
    assert vm.abstract == ""
    assert vm.sections[0].id == "sec-abstract"

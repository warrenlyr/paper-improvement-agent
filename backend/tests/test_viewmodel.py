from app.api.viewmodel import build_view
from tests.helpers import make_document, make_reference


def test_text_and_citation_runs_with_labels():
    vm = build_view(make_document(), "ieee")
    runs = vm.sections[0].blocks[0].runs
    assert [r.kind for r in runs] == ["text", "citation", "text"]
    assert runs[0].text == "Prior work exists "
    assert runs[1].citation_id == "cit-0"
    assert "1" in runs[1].label
    assert runs[1].reference_ids == ["ref-0"]


def test_reference_vm_carries_parse_and_resolution_state():
    doc = make_document()
    doc.references.append(make_reference("ref-1", title="Never Cited"))
    vm = build_view(doc, "ieee")
    by_id = {r.id: r for r in vm.references}
    assert by_id["ref-0"].cited is True
    assert by_id["ref-1"].cited is False  # uncited stays VISIBLE in the list
    assert by_id["ref-0"].title == "Prior Work"
    assert by_id["ref-0"].year == 2019
    assert by_id["ref-0"].resolution.status == "pending"


def test_bibliography_and_report_included():
    vm = build_view(make_document(), "ieee")
    assert len(vm.bibliography) == 1
    assert vm.parse_report.overall_confidence == 0.0  # raw report from the doc
    assert vm.style == "ieee"
    assert vm.title == "A Tiny Paper"


def test_apa_style_changes_labels():
    vm = build_view(make_document(), "apa")
    label = vm.sections[0].blocks[0].runs[1].label
    assert "Hopper" in label and "2019" in label


def test_csl_year_guards_malformed_date_parts():
    # NOTE: citeproc itself rejects malformed issued dates at render time, so the
    # guard is tested directly; parse/resolve paths never produce these shapes.
    from app.api.viewmodel import _csl_year

    assert _csl_year({"issued": {"date-parts": [[]]}}) is None
    assert _csl_year({"issued": {"date-parts": []}}) is None
    assert _csl_year({}) is None
    assert _csl_year({"issued": {"date-parts": [[2019]]}}) == 2019

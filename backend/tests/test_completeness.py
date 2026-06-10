from app.ir.models import TextRun
from app.parser.completeness import run_completeness_checks
from tests.helpers import make_document, make_reference


def test_clean_document_yields_nothing():
    warnings, suspected = run_completeness_checks(make_document())
    assert warnings == []
    assert suspected == []


def test_uncited_reference_is_warned():
    doc = make_document()
    doc.references.append(make_reference("ref-1", title="Never Cited"))
    warnings, _ = run_completeness_checks(doc)
    assert any("ref-1" in w and "never cited" in w for w in warnings)


def test_untagged_numeric_marker_is_suspected():
    doc = make_document()
    doc.sections[0].blocks[0].content.append(TextRun(text=" Related results appear in [7]."))
    _, suspected = run_completeness_checks(doc)
    assert any("[7]" in s for s in suspected)


def test_marker_beyond_reference_count_is_reported():
    doc = make_document()  # exactly 1 reference
    doc.sections[0].blocks[0].content.append(TextRun(text=" See [23] for details."))
    _, suspected = run_completeness_checks(doc)
    assert any("reference list has 1 entries" in s for s in suspected)


def test_untagged_author_year_marker_is_suspected():
    doc = make_document()
    doc.sections[0].blocks[0].content.append(TextRun(text=" This mirrors (Smith et al., 2020)."))
    _, suspected = run_completeness_checks(doc)
    assert any("Smith" in s for s in suspected)

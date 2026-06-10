"""Smoke tests over real recorded GROBID TEI (Task 9 fixtures).

Structural assertions only — exact content varies with GROBID version.
"""

import pathlib

import pytest

from app.ir.validate import validate_document
from app.parser.tei_mapper import map_tei_to_document

FIXTURES = pathlib.Path(__file__).parent / "fixtures" / "tei"
RECORDED = [p for p in sorted(FIXTURES.glob("*.tei.xml")) if p.name != "minimal.tei.xml"]


@pytest.mark.parametrize("path", RECORDED, ids=lambda p: p.stem)
def test_recorded_fixture_maps_to_consistent_ir(path):
    doc = map_tei_to_document(path.read_text(), path.name)
    assert doc.metadata.title
    assert len(doc.sections) >= 3
    assert len(doc.references) >= 10
    assert len(doc.citations) >= 10
    assert all(c.context_sentence for c in doc.citations)
    assert validate_document(doc) == []

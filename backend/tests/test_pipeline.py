import pathlib

import respx
from httpx import Response

from app.config import Settings
from app.parser.pipeline import parse_pdf

MINIMAL = (
    pathlib.Path(__file__).parent / "fixtures" / "tei" / "minimal.tei.xml"
).read_text()


@respx.mock
async def test_parse_pdf_assembles_document_and_report():
    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(200, text=MINIMAL)
    )
    doc = await parse_pdf(b"%PDF-fake", "tiny.pdf", Settings(grobid_url="http://grobid.test"))
    assert doc.metadata.title == "A Tiny Paper"
    assert doc.parse_report.unparseable_refs == []
    assert doc.parse_report.low_confidence_items == []
    assert doc.parse_report.overall_confidence == 1.0

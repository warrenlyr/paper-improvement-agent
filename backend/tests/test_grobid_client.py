import httpx
import pytest
import respx
from httpx import Response

from app.parser.grobid import GrobidError, process_fulltext


@respx.mock
async def test_returns_tei_on_success():
    route = respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(200, text="<TEI>ok</TEI>")
    )
    tei = await process_fulltext(b"%PDF-fake", "x.pdf", "http://grobid.test")
    assert tei == "<TEI>ok</TEI>"
    sent = route.calls.last.request
    assert b'name="segmentSentences"\r\n\r\n1' in sent.content
    assert b'name="includeRawCitations"\r\n\r\n1' in sent.content
    assert b'name="consolidateHeader"\r\n\r\n0' in sent.content
    assert b'name="consolidateCitations"\r\n\r\n0' in sent.content


@respx.mock
async def test_raises_grobid_error_on_500():
    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(500, text="boom")
    )
    with pytest.raises(GrobidError):
        await process_fulltext(b"%PDF-fake", "x.pdf", "http://grobid.test")


@respx.mock
async def test_raises_grobid_error_when_unreachable():
    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        side_effect=httpx.ConnectError("connection refused")
    )
    with pytest.raises(GrobidError):
        await process_fulltext(b"%PDF-fake", "x.pdf", "http://grobid.test")


@respx.mock
async def test_raises_grobid_error_on_204_no_extractable_content():
    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(204)
    )
    with pytest.raises(GrobidError, match="204"):
        await process_fulltext(b"%PDF-fake", "x.pdf", "http://grobid.test")

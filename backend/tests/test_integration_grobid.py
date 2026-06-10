"""End-to-end parse against a live GROBID container. Auto-skips when GROBID is down.

Run with: docker compose up -d grobid && uv run pytest tests/test_integration_grobid.py -v
"""

import httpx
import pytest

from app.config import Settings
from app.ir.validate import validate_document
from app.parser.pipeline import parse_pdf

GROBID_URL = "http://localhost:8070"


def _grobid_running() -> bool:
    try:
        return httpx.get(f"{GROBID_URL}/api/isalive", timeout=2).text.strip() == "true"
    except httpx.HTTPError:
        return False


@pytest.mark.skipif(not _grobid_running(), reason="GROBID container not running")
async def test_parse_real_arxiv_pdf():
    pdf = httpx.get(
        "https://arxiv.org/pdf/1706.03762", follow_redirects=True, timeout=60
    ).content
    doc = await parse_pdf(pdf, "attention.pdf", Settings(grobid_url=GROBID_URL))
    assert "attention" in doc.metadata.title.lower()
    assert len(doc.sections) >= 5
    assert len(doc.references) >= 20
    assert len(doc.citations) >= 30
    assert validate_document(doc) == []

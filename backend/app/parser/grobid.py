"""GROBID REST client: PDF in, TEI XML out.

Any failure raises GrobidError — surfaced to the user as an explicit parse
failure, never a silent degraded parse (DESIGN_DECISIONS §2).
"""

import httpx


class GrobidError(Exception):
    """GROBID could not process the document."""


async def process_fulltext(pdf_bytes: bytes, filename: str, base_url: str) -> str:
    data = {
        "segmentSentences": "1",  # sentence-level <s> elements -> context sentences
        "includeRawCitations": "1",  # raw reference strings preserved verbatim
        "consolidateHeader": "0",  # resolution is OUR stage, not GROBID's
        "consolidateCitations": "0",
    }
    try:
        async with httpx.AsyncClient(base_url=base_url, timeout=120) as client:
            resp = await client.post(
                "/api/processFulltextDocument",
                files={"input": (filename, pdf_bytes, "application/pdf")},
                data=data,
            )
    except httpx.HTTPError as exc:
        raise GrobidError(f"GROBID unreachable: {exc}") from exc
    if resp.status_code == 204:
        raise GrobidError("GROBID returned 204: could not extract content from this PDF")
    if resp.status_code != 200:
        raise GrobidError(f"GROBID returned {resp.status_code}: {resp.text[:200]}")
    return resp.text

"""Record GROBID TEI fixtures from real arXiv PDFs.

Requires GROBID running: docker compose up -d grobid
Run from backend/: PYTHONPATH=. uv run python scripts/record_fixtures.py
"""

import asyncio
import pathlib

import httpx

from app.parser.grobid import process_fulltext

PAPERS = {
    # numbered citation style
    "attention_is_all_you_need": "https://arxiv.org/pdf/1706.03762",
    # author-year citation style
    "bert": "https://arxiv.org/pdf/1810.04805",
}

OUT_DIR = pathlib.Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "tei"


async def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for name, url in PAPERS.items():
        pdf = httpx.get(url, follow_redirects=True, timeout=60).content
        tei = await process_fulltext(pdf, f"{name}.pdf", "http://localhost:8070")
        out = OUT_DIR / f"{name}.tei.xml"
        out.write_text(tei)
        print(f"recorded {name}: {len(tei)} chars -> {out}")


if __name__ == "__main__":
    asyncio.run(main())

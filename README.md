# Paper Improvement Agent

Upload a research paper PDF, see exactly how it was parsed (structure, citations,
references, honest parse report), get a peer review grounded in OpenAlex/Semantic
Scholar, and edit the paper with natural-language commands — citations kept intact.

System design: [`docs/SYSTEM_DESIGN.md`](docs/SYSTEM_DESIGN.md) ·
Decision log: [`docs/DESIGN_DECISIONS.md`](docs/DESIGN_DECISIONS.md)

**Status:** parse → resolve → parse-view UI working (Plans 1–2). Peer review and
NL editing (Plans 3–4) in progress.

## Quickstart (dev)

Prereqs: Docker, [uv](https://docs.astral.sh/uv/), Node 20+.

```bash
cp .env.example .env.local       # fill in real keys (OpenAlex key required since Feb 2026)
docker compose up -d grobid      # PDF→TEI parser (first pull ~several hundred MB)
cd backend && uv sync && uv run uvicorn app.main:app --port 8000   # terminal 1
cd frontend && npm install && npm run dev                          # terminal 2
```

Open http://localhost:5173 and upload a research-paper PDF (arXiv papers work well).

- Tests: `cd backend && uv run pytest` (the GROBID integration test auto-skips if the container is down)
- CLI parse (no UI): `cd backend && PYTHONPATH=. uv run python scripts/parse_pdf.py paper.pdf`

## Known limitations (current build)

- Text + citations only: figures, tables, and display equations are out of scope by design
  (surfaced, not silently mangled — see `docs/DESIGN_DECISIONS.md` §7.6).
- GROBID header quirks pass through honestly (e.g. some arXiv PDFs get license text glued
  to the title); the ParseReport panel surfaces parse confidence and warnings.
- citeproc-py 0.9.3 returns empty in-text labels for the IEEE style file (upstream bug);
  the renderer falls back to citeproc's own document-order numbering for the label text.
- Uploads are unbounded and not MIME-checked; non-PDFs simply fail parsing with an honest error.

# Plan 1 — Scaffold, IR Foundations & Parse Pipeline

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Monorepo scaffold plus the deterministic core: IR models + consistency validator, citeproc rendering, and the full PDF→IR parse pipeline (GROBID → TEI→IR mapping → completeness checks → ParseReport), all fixture-tested.

**Architecture:** Implements Phases 0–2 of `docs/superpowers/specs/2026-06-10-implementation-design.md`. Everything in this plan is deterministic (no LLM): Pydantic IR models are the contract; GROBID (Docker, CRF image) does PDF→TEI; an lxml mapper does TEI→IR with CSL-JSON references and structurally-anchored citation nodes; citeproc-py renders labels/bibliography; completeness checks fill the ParseReport. TDD throughout — unit tests run with no network and no GROBID; one recorded-fixture suite plus one gated integration test.

**Tech Stack:** Python 3.12, uv, FastAPI, Pydantic v2, lxml, citeproc-py + citeproc-py-styles, httpx + respx, pytest + pytest-asyncio, ruff; Vite + React + TypeScript; GROBID CRF Docker image.

**Follow-on plans (written after this one executes):** Plan 2 = spec Phases 3–4 (resolve, store, API, first UI) · Plan 3 = Phase 5 (peer review) · Plan 4 = Phases 6–7+8 (editing + guard, export, ship).

---

### Task 1: Backend scaffold (uv + FastAPI + pytest)

**Files:**
- Create: `backend/pyproject.toml`
- Create: `backend/app/__init__.py`
- Create: `backend/app/main.py`
- Create: `backend/tests/__init__.py`
- Test: `backend/tests/test_health.py`

- [ ] **Step 1: Write `backend/pyproject.toml`**

```toml
[project]
name = "paper-improvement-backend"
version = "0.1.0"
description = "Paper Improvement Agent backend"
requires-python = ">=3.12"
dependencies = [
    "fastapi>=0.115",
    "uvicorn[standard]>=0.30",
    "pydantic>=2.7",
    "pydantic-settings>=2.3",
    "httpx>=0.27",
    "lxml>=5.2",
    "citeproc-py>=0.8",
    "citeproc-py-styles>=0.1.3",
]

[dependency-groups]
dev = [
    "pytest>=8.2",
    "pytest-asyncio>=0.23",
    "respx>=0.21",
    "ruff>=0.4",
]

[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]

[tool.ruff]
line-length = 100
```

- [ ] **Step 2: Write the failing test**

`backend/app/__init__.py` and `backend/tests/__init__.py`: empty files.

`backend/tests/test_health.py`:

```python
from fastapi.testclient import TestClient

from app.main import create_app


def test_health():
    client = TestClient(create_app())
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}
```

- [ ] **Step 3: Run test to verify it fails**

Run: `cd backend && uv sync && uv run pytest -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.main'`

- [ ] **Step 4: Write minimal implementation**

`backend/app/main.py`:

```python
from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="Paper Improvement Agent")

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    return app


app = create_app()
```

- [ ] **Step 5: Run test to verify it passes**

Run: `cd backend && uv run pytest -v`
Expected: `1 passed`

- [ ] **Step 6: Lint**

Run: `cd backend && uv run ruff check .`
Expected: `All checks passed!`

- [ ] **Step 7: Commit**

```bash
git add backend/
git commit -m "feat: backend scaffold (uv + FastAPI + pytest)"
```

---

### Task 2: Frontend scaffold (Vite + React + TS)

**Files:**
- Create: `frontend/` (Vite template output)

- [ ] **Step 1: Generate the Vite app**

Run from repo root:

```bash
npm create vite@latest frontend -- --template react-ts
cd frontend && npm install
```

- [ ] **Step 2: Verify it builds**

Run: `cd frontend && npm run build`
Expected: `vite build` completes with a `dist/` output and no type errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/
git commit -m "feat: frontend scaffold (Vite + React + TS)"
```

(The Vite template ships its own `frontend/.gitignore` covering `node_modules/` and `dist/`.)

---

### Task 3: Env convention + settings

**Files:**
- Create: `.env.example`
- Modify: `.gitignore` (append entries)
- Create: `backend/app/config.py`
- Test: `backend/tests/test_config.py`

Convention (from the spec): `.env.example` is committed documentation; real keys live in `.env.local`, which is gitignored and read by the backend (and later by docker-compose).

- [ ] **Step 1: Write `.env.example`**

```bash
# Copy to .env.local and fill in real values. .env.local is gitignored.
ANTHROPIC_API_KEY=sk-ant-your-key-here
OPENALEX_API_KEY=your-openalex-key-here          # free key — required since Feb 2026
SEMANTIC_SCHOLAR_API_KEY=your-s2-key-here        # free; 1 req/s dedicated
GROBID_URL=http://localhost:8070
```

- [ ] **Step 2: Append to `.gitignore`** (keep existing content; add these lines if not present)

```
.env.local
__pycache__/
*.pyc
.venv/
```

- [ ] **Step 3: Write the failing test**

`backend/tests/test_config.py`:

```python
from app.config import Settings


def test_settings_have_safe_defaults():
    s = Settings(_env_file=None)
    assert s.grobid_url == "http://localhost:8070"
    assert s.anthropic_api_key == ""
```

- [ ] **Step 4: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.config'`

- [ ] **Step 5: Write minimal implementation**

`backend/app/config.py`:

```python
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """App settings. Real keys come from .env.local (gitignored); .env.example documents them."""

    model_config = SettingsConfigDict(
        env_file=("../.env.local", ".env.local"),
        extra="ignore",
    )

    anthropic_api_key: str = ""
    openalex_api_key: str = ""
    semantic_scholar_api_key: str = ""
    grobid_url: str = "http://localhost:8070"
```

- [ ] **Step 6: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/test_config.py -v`
Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add .env.example .gitignore backend/app/config.py backend/tests/test_config.py
git commit -m "feat: env convention (.env.example committed, .env.local local-only) + Settings"
```

---

### Task 4: docker-compose with GROBID

**Files:**
- Create: `docker-compose.yml`

- [ ] **Step 1: Verify the GROBID CRF image tag exists**

Run: `docker pull lfoppiano/grobid:0.8.1`
Expected: pull succeeds (this is the lightweight CRF-only image, ~hundreds of MB — not the multi-GB full deep-learning image). If the tag is missing, check https://grobid.readthedocs.io/en/latest/Grobid-docker/ for the current CRF-only tag and pin that instead.

- [ ] **Step 2: Write `docker-compose.yml`**

```yaml
services:
  grobid:
    image: lfoppiano/grobid:0.8.1
    ports:
      - "8070:8070"
    healthcheck:
      test: ["CMD", "wget", "-qO-", "http://localhost:8070/api/isalive"]
      interval: 10s
      timeout: 5s
      retries: 12

  # backend and frontend services are added in Plan 4 (ship phase).
```

- [ ] **Step 3: Verify GROBID comes up**

Run: `docker compose up -d grobid` then (after ~30s) `curl -s http://localhost:8070/api/isalive`
Expected: `true`

- [ ] **Step 4: Commit**

```bash
git add docker-compose.yml
git commit -m "feat: docker-compose with GROBID CRF service"
```

---

### Task 5: IR models (TDD)

**Files:**
- Create: `backend/app/ir/__init__.py`
- Create: `backend/app/ir/models.py`
- Create: `backend/tests/helpers.py`
- Test: `backend/tests/test_ir_models.py`

The IR schema comes from `docs/SYSTEM_DESIGN.md` §2: block content is **ordered inline nodes** (`TextRun` | `CitationNode`), never flat strings with offsets; `references[]` (CSL-JSON, what is cited) and `citations[]` (anchors, where markers appear) are separate lists.

- [ ] **Step 1: Write the test helper**

`backend/tests/helpers.py`:

```python
"""Factories for small, valid IR documents used across test suites."""

from app.ir.models import (
    Block,
    CitationNode,
    Document,
    DocumentMetadata,
    InTextCitation,
    Reference,
    Section,
    TextRun,
)


def make_reference(
    ref_id: str,
    title: str = "Prior Work",
    author_family: str = "Hopper",
    year: int = 2019,
) -> Reference:
    return Reference(
        id=ref_id,
        raw_string=f"{author_family}. {title}. {year}.",
        csl={
            "title": title,
            "author": [{"family": author_family, "given": "G."}],
            "issued": {"date-parts": [[year]]},
            "type": "article-journal",
        },
        parse_confidence=1.0,
    )


def make_document() -> Document:
    """One section, one block reading 'Prior work exists [cit-0].' citing ref-0."""
    return Document(
        metadata=DocumentMetadata(title="A Tiny Paper", source_filename="tiny.pdf"),
        sections=[
            Section(
                id="sec-0",
                heading="Introduction",
                blocks=[
                    Block(
                        id="sec-0/p-0",
                        content=[
                            TextRun(text="Prior work exists "),
                            CitationNode(citation_id="cit-0"),
                            TextRun(text="."),
                        ],
                    )
                ],
            )
        ],
        references=[make_reference("ref-0")],
        citations=[
            InTextCitation(
                id="cit-0",
                reference_ids=["ref-0"],
                block_id="sec-0/p-0",
                context_sentence="Prior work exists [1].",
            )
        ],
    )
```

- [ ] **Step 2: Write the failing tests**

`backend/tests/test_ir_models.py`:

```python
from app.ir.models import Block, CitationNode, Document, TextRun
from tests.helpers import make_document


def test_document_json_round_trip():
    doc = make_document()
    restored = Document.model_validate_json(doc.model_dump_json())
    assert restored == doc


def test_inline_nodes_parse_by_kind():
    block = Block.model_validate(
        {
            "id": "sec-0/p-0",
            "content": [
                {"kind": "text", "text": "Prior work exists "},
                {"kind": "citation", "citation_id": "cit-0"},
            ],
        }
    )
    assert isinstance(block.content[0], TextRun)
    assert isinstance(block.content[1], CitationNode)


def test_reference_defaults_are_honest():
    doc = make_document()
    ref = doc.references[0]
    assert ref.parse_status == "parsed"
    assert ref.resolution.status == "pending"
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_ir_models.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.ir'`

- [ ] **Step 4: Write the implementation**

`backend/app/ir/__init__.py`: empty file.

`backend/app/ir/models.py`:

```python
"""The IR (Intermediate Representation): the canonical per-document data model.

Everything downstream of parsing reads/writes this — never raw PDF or raw text.
See docs/SYSTEM_DESIGN.md §2. Two lists, two jobs:
- references[] (CSL-JSON) = WHAT is cited (bibliography; no position).
- citations[] (anchors)   = WHERE each marker appears (one per occurrence).
Position is structural: a CitationNode in a block's ordered inline nodes.
"""

from typing import Annotated, Literal, Union

from pydantic import BaseModel, Field


class TextRun(BaseModel):
    kind: Literal["text"] = "text"
    text: str


class CitationNode(BaseModel):
    kind: Literal["citation"] = "citation"
    citation_id: str


InlineNode = Annotated[Union[TextRun, CitationNode], Field(discriminator="kind")]


class Block(BaseModel):
    id: str  # stable, e.g. "sec-3/p-2"
    kind: Literal["paragraph", "caption", "list_item"] = "paragraph"
    content: list[InlineNode]


class Section(BaseModel):
    id: str  # stable, e.g. "sec-3"
    heading: str
    level: int = 1
    blocks: list[Block]


class InTextCitation(BaseModel):
    """An anchor: one per marker occurrence, captured at parse time."""

    id: str  # stable, e.g. "cit-12"; referenced by a CitationNode in some block
    reference_ids: list[str]
    block_id: str
    context_sentence: str


class Resolution(BaseModel):
    status: Literal["pending", "resolved", "unresolved"] = "pending"
    source: Literal["openalex", "semantic_scholar"] | None = None
    matched_id: str | None = None
    url: str | None = None
    match_confidence: float | None = None


class Reference(BaseModel):
    id: str  # stable, e.g. "ref-12"
    raw_string: str  # exactly as parsed from the PDF
    csl: dict = Field(default_factory=dict)  # CSL-JSON (may be partial after parse)
    parse_confidence: float = 0.0
    parse_status: Literal["parsed", "unparseable"] = "parsed"
    resolution: Resolution = Field(default_factory=Resolution)


class ParseReport(BaseModel):
    overall_confidence: float = 0.0
    warnings: list[str] = Field(default_factory=list)
    unparseable_refs: list[str] = Field(default_factory=list)
    suspected_missing: list[str] = Field(default_factory=list)
    low_confidence_items: list[str] = Field(default_factory=list)


class DocumentMetadata(BaseModel):
    title: str = ""
    authors: list[str] = Field(default_factory=list)
    abstract: str = ""
    doi: str | None = None
    detected_style: str | None = None
    source_filename: str = ""


class Document(BaseModel):
    metadata: DocumentMetadata
    sections: list[Section]
    references: list[Reference]
    citations: list[InTextCitation]
    parse_report: ParseReport = Field(default_factory=ParseReport)
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_ir_models.py -v`
Expected: `3 passed`

- [ ] **Step 6: Commit**

```bash
git add backend/app/ir/ backend/tests/helpers.py backend/tests/test_ir_models.py
git commit -m "feat: IR models — inline-node blocks, CSL references, citation anchors"
```

---

### Task 6: IR consistency validator (TDD)

**Files:**
- Create: `backend/app/ir/validate.py`
- Test: `backend/tests/test_ir_validate.py`

The IR has dual bookkeeping by design: a `CitationNode` in block content AND an `InTextCitation` anchor with a `block_id`. This validator enforces their agreement — the citation-preservation guard (Plan 4) depends on it.

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_ir_validate.py`:

```python
from app.ir.models import CitationNode, TextRun
from app.ir.validate import validate_document
from tests.helpers import make_document


def test_consistent_document_has_no_violations():
    assert validate_document(make_document()) == []


def test_node_without_anchor_is_flagged():
    doc = make_document()
    doc.sections[0].blocks[0].content.append(CitationNode(citation_id="cit-ghost"))
    violations = validate_document(doc)
    assert any("cit-ghost" in v and "no anchor" in v for v in violations)


def test_anchor_without_node_is_flagged():
    doc = make_document()
    doc.sections[0].blocks[0].content = [TextRun(text="All citations gone.")]
    violations = validate_document(doc)
    assert any("cit-0" in v and "no citation node" in v for v in violations)


def test_anchor_block_mismatch_is_flagged():
    doc = make_document()
    doc.citations[0].block_id = "sec-9/p-9"
    violations = validate_document(doc)
    assert any("cit-0" in v for v in violations)


def test_anchor_with_unknown_reference_is_flagged():
    doc = make_document()
    doc.citations[0].reference_ids = ["ref-ghost"]
    violations = validate_document(doc)
    assert any("ref-ghost" in v for v in violations)


def test_duplicate_citation_node_is_flagged():
    doc = make_document()
    doc.sections[0].blocks[0].content.append(CitationNode(citation_id="cit-0"))
    violations = validate_document(doc)
    assert any("more than one" in v for v in violations)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_ir_validate.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.ir.validate'`

- [ ] **Step 3: Write the implementation**

`backend/app/ir/validate.py`:

```python
"""IR consistency validator.

Enforces SYSTEM_DESIGN §2 invariants: every CitationNode has an anchor, every
anchor has exactly one node in the block it claims, and every anchor points at
real references. Returns human-readable violations; empty list = consistent.
"""

from app.ir.models import Block, CitationNode, Document


def validate_document(doc: Document) -> list[str]:
    violations: list[str] = []

    anchors = {c.id: c for c in doc.citations}
    reference_ids = {r.id for r in doc.references}
    blocks: dict[str, Block] = {b.id: b for s in doc.sections for b in s.blocks}

    node_locations: dict[str, str] = {}
    for block in blocks.values():
        for node in block.content:
            if not isinstance(node, CitationNode):
                continue
            if node.citation_id in node_locations:
                violations.append(
                    f"citation node {node.citation_id} appears in more than one place"
                )
                continue
            node_locations[node.citation_id] = block.id
            if node.citation_id not in anchors:
                violations.append(
                    f"block {block.id} has citation node {node.citation_id} "
                    "with no anchor in citations[]"
                )

    for anchor in doc.citations:
        if anchor.id not in node_locations:
            violations.append(f"anchor {anchor.id} has no citation node in any block")
        elif anchor.block_id != node_locations[anchor.id]:
            violations.append(
                f"anchor {anchor.id} claims block {anchor.block_id} but its node "
                f"is in block {node_locations[anchor.id]}"
            )
        if anchor.block_id not in blocks:
            violations.append(
                f"anchor {anchor.id} points at unknown block {anchor.block_id}"
            )
        for ref_id in anchor.reference_ids:
            if ref_id not in reference_ids:
                violations.append(
                    f"anchor {anchor.id} points at unknown reference {ref_id}"
                )

    return violations
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_ir_validate.py -v`
Expected: `6 passed`

- [ ] **Step 5: Commit**

```bash
git add backend/app/ir/validate.py backend/tests/test_ir_validate.py
git commit -m "feat: IR consistency validator (node/anchor/reference agreement)"
```

---

### Task 7: citeproc rendering wrapper (TDD)

**Files:**
- Create: `backend/app/references/__init__.py`
- Create: `backend/app/references/render.py`
- Test: `backend/tests/test_render.py`

This is the CSL mandate made concrete: labels and bibliography always come from citeproc-py over CSL-JSON — never from string templates. Numbering is a *render output*: splicing a new CitationNode earlier in the document renumbers everything automatically (SYSTEM_DESIGN §5.1).

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_render.py`:

```python
from app.ir.models import CitationNode, InTextCitation, TextRun
from app.references.render import render_document
from tests.helpers import make_document, make_reference


def _doc_with_two_citations():
    doc = make_document()
    doc.references.append(
        make_reference("ref-1", title="Newer Work", author_family="Lovelace", year=2021)
    )
    doc.citations.append(
        InTextCitation(
            id="cit-1",
            reference_ids=["ref-1"],
            block_id="sec-0/p-0",
            context_sentence="We extend it [2].",
        )
    )
    doc.sections[0].blocks[0].content += [
        TextRun(text=" We extend it "),
        CitationNode(citation_id="cit-1"),
        TextRun(text="."),
    ]
    return doc


def test_ieee_labels_are_numbered_in_document_order():
    view = render_document(_doc_with_two_citations(), "ieee")
    assert "1" in view.labels["cit-0"]
    assert "2" in view.labels["cit-1"]


def test_inserting_a_citation_renumbers_later_ones():
    doc = _doc_with_two_citations()
    doc.references.append(
        make_reference("ref-2", title="Oldest Work", author_family="Babbage", year=1843)
    )
    doc.citations.append(
        InTextCitation(
            id="cit-2",
            reference_ids=["ref-2"],
            block_id="sec-0/p-0",
            context_sentence="Earliest result.",
        )
    )
    # splice the new citation at the very front of the block
    doc.sections[0].blocks[0].content.insert(0, CitationNode(citation_id="cit-2"))
    view = render_document(doc, "ieee")
    assert "1" in view.labels["cit-2"]
    assert "2" in view.labels["cit-0"]
    assert "3" in view.labels["cit-1"]


def test_apa_labels_use_author_year():
    view = render_document(make_document(), "apa")
    assert "Hopper" in view.labels["cit-0"]
    assert "2019" in view.labels["cit-0"]


def test_bibliography_lists_every_reference():
    view = render_document(_doc_with_two_citations(), "ieee")
    assert len(view.bibliography) == 2


def test_unparseable_reference_falls_back_to_raw_string():
    doc = make_document()
    doc.references[0].parse_status = "unparseable"
    doc.references[0].csl = {}
    view = render_document(doc, "ieee")
    assert any("Hopper" in entry for entry in view.bibliography)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_render.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.references'`

- [ ] **Step 3: Write the implementation**

`backend/app/references/__init__.py`: empty file.

`backend/app/references/render.py`:

```python
"""Rendering CSL-JSON references through citeproc-py.

Owns everything style-related: in-text labels and the formatted bibliography.
Labels are recomputed from document order on every render, so inserting a
citation renumbers automatically (SYSTEM_DESIGN §5.1). Citations are never
formatted by hand — that is the CSL mandate.
"""

from citeproc import (
    Citation,
    CitationItem,
    CitationStylesBibliography,
    CitationStylesStyle,
    formatter,
)
from citeproc.source.json import CiteProcJSON
from citeproc_py_styles import get_style_filepath
from pydantic import BaseModel

from app.ir.models import Document


class RenderedView(BaseModel):
    labels: dict[str, str]  # anchor id -> in-text label, e.g. "[1]" or "(Hopper, 2019)"
    bibliography: list[str]  # formatted entries, citeproc order


class UnknownReferenceError(Exception):
    pass


def render_document(doc: Document, style_name: str) -> RenderedView:
    csl_items = []
    for ref in doc.references:
        # Unparseable refs still render (raw string as title) — nothing is dropped silently.
        item = dict(ref.csl) if ref.parse_status == "parsed" else {"title": ref.raw_string}
        item["id"] = ref.id
        item.setdefault("type", "article-journal")
        csl_items.append(item)

    source = CiteProcJSON(csl_items)
    style = CitationStylesStyle(get_style_filepath(style_name), validate=False)
    bibliography = CitationStylesBibliography(style, source, formatter.plain)

    per_anchor: list[tuple[str, Citation]] = []
    for anchor in _anchors_in_document_order(doc):
        citation = Citation([CitationItem(rid) for rid in anchor.reference_ids])
        bibliography.register(citation)
        per_anchor.append((anchor.id, citation))

    labels = {
        anchor_id: str(bibliography.cite(citation, _raise_unknown))
        for anchor_id, citation in per_anchor
    }
    entries = [str(item) for item in bibliography.bibliography()]
    return RenderedView(labels=labels, bibliography=entries)


def _anchors_in_document_order(doc: Document):
    anchors = {c.id: c for c in doc.citations}
    for section in doc.sections:
        for block in section.blocks:
            for node in block.content:
                if node.kind == "citation" and node.citation_id in anchors:
                    yield anchors[node.citation_id]


def _raise_unknown(citation_item):
    raise UnknownReferenceError(
        f"citation refers to unknown reference {citation_item.key!r}"
    )
```

Implementation notes:
- citeproc-py lowercases item keys internally — our ids (`ref-0`) are already lowercase, so this is a non-issue, but never use uppercase reference ids.
- `formatter.plain` keeps assertions style-stable; HTML output is a later concern (view model, Plan 2).
- CSL items must carry a `type`; the mapper (Task 10) defaults to `article-journal`, and this module enforces the same default defensively.

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_render.py -v`
Expected: `5 passed`
If citeproc emits warnings about unsupported style features, they are noise — assertions only check label/bibliography content.

- [ ] **Step 5: Commit**

```bash
git add backend/app/references/ backend/tests/test_render.py
git commit -m "feat: citeproc-py rendering — labels + bibliography from CSL-JSON"
```

---

### Task 8: GROBID client (TDD)

**Files:**
- Create: `backend/app/parser/__init__.py`
- Create: `backend/app/parser/grobid.py`
- Test: `backend/tests/test_grobid_client.py`

Per the design: a GROBID failure surfaces as an **explicit parse failure** (`GrobidError`) — no degraded fallback parse in this build. Consolidation is explicitly off: resolution against OpenAlex/S2 is our own downstream stage.

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_grobid_client.py`:

```python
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
    assert b"segmentSentences" in sent.content
    assert b"includeRawCitations" in sent.content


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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_grobid_client.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.parser'`

- [ ] **Step 3: Write the implementation**

`backend/app/parser/__init__.py`: empty file.

`backend/app/parser/grobid.py`:

```python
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
    if resp.status_code != 200:
        raise GrobidError(f"GROBID returned {resp.status_code}: {resp.text[:200]}")
    return resp.text
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_grobid_client.py -v`
Expected: `3 passed`

- [ ] **Step 5: Commit**

```bash
git add backend/app/parser/ backend/tests/test_grobid_client.py
git commit -m "feat: GROBID client with explicit-failure contract"
```

---

### Task 9: Record real TEI fixtures

**Files:**
- Create: `backend/scripts/record_fixtures.py`
- Create (output): `backend/tests/fixtures/tei/attention_is_all_you_need.tei.xml`
- Create (output): `backend/tests/fixtures/tei/bert.tei.xml`

Two real arXiv papers, two citation styles: *Attention Is All You Need* (numbered `[1]`) and *BERT* (author-year `(Devlin et al., 2019)`). The recorded TEI makes the mapper test suite real-world without needing GROBID at test time.

- [ ] **Step 1: Write the recording script**

`backend/scripts/record_fixtures.py`:

```python
"""Record GROBID TEI fixtures from real arXiv PDFs.

Requires GROBID running: docker compose up -d grobid
Run from backend/: uv run python scripts/record_fixtures.py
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
```

- [ ] **Step 2: Run it (GROBID must be up)**

Run: `docker compose up -d grobid && cd backend && uv run python scripts/record_fixtures.py`
Expected output (sizes vary):

```
recorded attention_is_all_you_need: ~200000 chars -> .../tests/fixtures/tei/attention_is_all_you_need.tei.xml
recorded bert: ~250000 chars -> .../tests/fixtures/tei/bert.tei.xml
```

- [ ] **Step 3: Sanity-check the TEI** (eyeball, no test)

Run: `grep -c "biblStruct" backend/tests/fixtures/tei/attention_is_all_you_need.tei.xml`
Expected: a number well above 30 (the paper has ~40 references; each appears as a `biblStruct`).

- [ ] **Step 4: Commit**

```bash
git add backend/scripts/record_fixtures.py backend/tests/fixtures/tei/
git commit -m "test: record real GROBID TEI fixtures (numbered + author-year styles)"
```

---

### Task 10: TEI→IR mapper — metadata + bibliography→CSL (TDD)

**Files:**
- Create: `backend/tests/fixtures/tei/minimal.tei.xml`
- Create: `backend/app/parser/tei_mapper.py`
- Test: `backend/tests/test_tei_mapper_refs.py`

Unit tests run against a **handcrafted minimal TEI** that mirrors GROBID's exact output shape — deterministic and readable. (Recorded-fixture smoke tests come in Task 11.) The body mapper is stubbed here and implemented in Task 11.

- [ ] **Step 1: Write the minimal TEI fixture**

`backend/tests/fixtures/tei/minimal.tei.xml`:

```xml
<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <teiHeader>
    <fileDesc>
      <titleStmt><title level="a" type="main">A Tiny Paper</title></titleStmt>
      <sourceDesc><biblStruct>
        <analytic>
          <author><persName><forename type="first">Ada</forename><surname>Lovelace</surname></persName></author>
        </analytic>
        <idno type="DOI">10.1234/tiny</idno>
      </biblStruct></sourceDesc>
    </fileDesc>
    <profileDesc><abstract><div><p><s>We study tiny things.</s></p></div></abstract></profileDesc>
  </teiHeader>
  <text>
    <body>
      <div><head n="1">Introduction</head>
        <p><s>Prior work exists <ref type="bibr" target="#b0">[1]</ref>.</s><s>We extend it.</s></p>
      </div>
    </body>
    <back>
      <div type="references">
        <listBibl>
          <biblStruct xml:id="b0">
            <analytic>
              <title level="a" type="main">Prior Work</title>
              <author><persName><forename type="first">Grace</forename><surname>Hopper</surname></persName></author>
            </analytic>
            <monogr>
              <title level="j">Journal of Things</title>
              <imprint><date type="published" when="2019"/><biblScope unit="volume">7</biblScope><biblScope unit="page" from="1" to="10"/></imprint>
            </monogr>
            <note type="raw_reference">G. Hopper. Prior Work. Journal of Things, 7:1-10, 2019.</note>
          </biblStruct>
        </listBibl>
      </div>
    </back>
  </text>
</TEI>
```

- [ ] **Step 2: Write the failing tests**

`backend/tests/test_tei_mapper_refs.py`:

```python
import pathlib

from app.parser.tei_mapper import map_tei_to_document

MINIMAL = (
    pathlib.Path(__file__).parent / "fixtures" / "tei" / "minimal.tei.xml"
).read_text()

UNPARSEABLE_BIBL = """<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><back><div><listBibl>
<biblStruct xml:id="b0"><note type="raw_reference">mystery reference 1999</note></biblStruct>
</listBibl></div></back></text></TEI>"""


def test_metadata_extracted():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    assert doc.metadata.title == "A Tiny Paper"
    assert doc.metadata.authors == ["Ada Lovelace"]
    assert doc.metadata.abstract == "We study tiny things."
    assert doc.metadata.doi == "10.1234/tiny"
    assert doc.metadata.source_filename == "tiny.pdf"


def test_reference_mapped_to_csl():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    [ref] = doc.references
    assert ref.id == "ref-0"
    assert ref.csl["title"] == "Prior Work"
    assert ref.csl["container-title"] == "Journal of Things"
    assert ref.csl["author"] == [{"family": "Hopper", "given": "Grace"}]
    assert ref.csl["issued"] == {"date-parts": [[2019]]}
    assert ref.csl["volume"] == "7"
    assert ref.csl["page"] == "1-10"
    assert ref.raw_string.startswith("G. Hopper.")
    assert ref.parse_status == "parsed"
    assert ref.parse_confidence == 1.0


def test_reference_with_no_fields_is_unparseable():
    doc = map_tei_to_document(UNPARSEABLE_BIBL, "x.pdf")
    [ref] = doc.references
    assert ref.parse_status == "unparseable"
    assert ref.raw_string == "mystery reference 1999"
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_tei_mapper_refs.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.parser.tei_mapper'`

- [ ] **Step 4: Write the implementation**

`backend/app/parser/tei_mapper.py`:

```python
"""TEI→IR mapper: GROBID's TEI XML becomes the canonical IR.

This is where TEI's imperfect fit to CSL-JSON is handled explicitly
(SYSTEM_DESIGN §3). Body mapping (sections, inline nodes, anchors) is
implemented in this module too — see _map_body.
"""

import itertools

from lxml import etree

from app.ir.models import (
    Block,
    CitationNode,
    Document,
    DocumentMetadata,
    InTextCitation,
    ParseReport,
    Reference,
    Section,
    TextRun,
)

TEI_NS = "http://www.tei-c.org/ns/1.0"
NS = {"tei": TEI_NS}
XML_ID = "{http://www.w3.org/XML/1998/namespace}id"


def map_tei_to_document(tei_xml: str, source_filename: str) -> Document:
    root = etree.fromstring(tei_xml.encode())
    references, biblid_to_refid = _map_references(root)
    sections, citations, warnings = _map_body(root, biblid_to_refid)
    return Document(
        metadata=_map_metadata(root, source_filename),
        sections=sections,
        references=references,
        citations=citations,
        parse_report=ParseReport(warnings=warnings),
    )


def _text(el) -> str:
    """Whitespace-normalized full text content of an element ('' if missing)."""
    if el is None:
        return ""
    return " ".join("".join(el.itertext()).split())


def _map_metadata(root, source_filename: str) -> DocumentMetadata:
    header = root.find(".//tei:teiHeader", NS)
    if header is None:
        return DocumentMetadata(source_filename=source_filename)
    authors = []
    for pers in header.findall(".//tei:sourceDesc//tei:author/tei:persName", NS):
        given = " ".join(_text(f) for f in pers.findall("tei:forename", NS)).strip()
        family = _text(pers.find("tei:surname", NS))
        name = f"{given} {family}".strip()
        if name:
            authors.append(name)
    abstract = " ".join(
        _text(p) for p in header.findall(".//tei:profileDesc/tei:abstract//tei:p", NS)
    ).strip()
    return DocumentMetadata(
        title=_text(header.find(".//tei:titleStmt/tei:title", NS)),
        authors=authors,
        abstract=abstract,
        doi=_text(header.find(".//tei:sourceDesc//tei:idno[@type='DOI']", NS)) or None,
        source_filename=source_filename,
    )


def _map_references(root) -> tuple[list[Reference], dict[str, str]]:
    references: list[Reference] = []
    biblid_to_refid: dict[str, str] = {}
    bibls = root.findall(".//tei:back//tei:listBibl/tei:biblStruct", NS)
    for i, bibl in enumerate(bibls):
        ref_id = f"ref-{i}"
        tei_id = bibl.get(XML_ID)
        if tei_id:
            biblid_to_refid[tei_id] = ref_id
        csl, confidence = _bibl_to_csl(bibl)
        status = "parsed" if ("title" in csl or "author" in csl) else "unparseable"
        references.append(
            Reference(
                id=ref_id,
                raw_string=_raw_reference(bibl),
                csl=csl,
                parse_confidence=confidence,
                parse_status=status,
            )
        )
    return references, biblid_to_refid


def _bibl_to_csl(bibl) -> tuple[dict, float]:
    csl: dict = {"type": "article-journal"}

    a_title = bibl.find("tei:analytic/tei:title", NS)
    m_title = bibl.find("tei:monogr/tei:title", NS)
    if a_title is not None:
        csl["title"] = _text(a_title)
        if m_title is not None:
            csl["container-title"] = _text(m_title)
    elif m_title is not None:
        csl["title"] = _text(m_title)

    authors = []
    for pers in bibl.findall(".//tei:author/tei:persName", NS):
        family = _text(pers.find("tei:surname", NS))
        given = " ".join(_text(f) for f in pers.findall("tei:forename", NS)).strip()
        if family:
            authors.append({"family": family, "given": given})
    if authors:
        csl["author"] = authors

    date = bibl.find(".//tei:imprint/tei:date[@type='published']", NS)
    when = date.get("when") if date is not None else None
    if when and len(when) >= 4 and when[:4].isdigit():
        csl["issued"] = {"date-parts": [[int(when[:4])]]}

    volume = bibl.find(".//tei:biblScope[@unit='volume']", NS)
    if volume is not None and _text(volume):
        csl["volume"] = _text(volume)
    page = bibl.find(".//tei:biblScope[@unit='page']", NS)
    if page is not None:
        if page.get("from"):
            to = page.get("to")
            csl["page"] = page.get("from") + (f"-{to}" if to else "")
        elif _text(page):
            csl["page"] = _text(page)

    doi = bibl.find(".//tei:idno[@type='DOI']", NS)
    if doi is not None and _text(doi):
        csl["DOI"] = _text(doi)

    confidence = sum(k in csl for k in ("title", "author", "issued")) / 3
    return csl, confidence


def _raw_reference(bibl) -> str:
    note = bibl.find("tei:note[@type='raw_reference']", NS)
    if note is not None:
        return _text(note)
    return _text(bibl)


def _map_body(root, biblid_to_refid):
    """Implemented in Task 11. Returns (sections, citations, warnings)."""
    return [], [], []
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_tei_mapper_refs.py -v`
Expected: `3 passed`

- [ ] **Step 6: Commit**

```bash
git add backend/app/parser/tei_mapper.py backend/tests/fixtures/tei/minimal.tei.xml backend/tests/test_tei_mapper_refs.py
git commit -m "feat: TEI->IR mapper — metadata + bibliography to CSL-JSON"
```

---

### Task 11: TEI→IR mapper — body, inline nodes, anchors (TDD)

**Files:**
- Modify: `backend/app/parser/tei_mapper.py` (replace the `_map_body` stub; add `_inline_nodes`, `_merge_text_runs`)
- Test: `backend/tests/test_tei_mapper_body.py`
- Test: `backend/tests/test_tei_mapper_fixtures.py`

The crux: in-text markers become `CitationNode`s spliced into the block's ordered inline nodes, each with an anchor carrying the **context sentence** (DESIGN_DECISIONS §3.1). Markers whose target doesn't resolve stay in the text as plain runs and produce a warning — surfaced, never dropped.

- [ ] **Step 1: Write the failing unit tests**

`backend/tests/test_tei_mapper_body.py`:

```python
import pathlib

from app.ir.validate import validate_document
from app.parser.tei_mapper import map_tei_to_document

MINIMAL = (
    pathlib.Path(__file__).parent / "fixtures" / "tei" / "minimal.tei.xml"
).read_text()


def test_body_sections_and_blocks():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    [section] = doc.sections
    assert section.id == "sec-0"
    assert section.heading == "Introduction"
    [block] = section.blocks
    assert block.id == "sec-0/p-0"


def test_citation_anchor_captured_with_context():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    [anchor] = doc.citations
    assert anchor.id == "cit-0"
    assert anchor.reference_ids == ["ref-0"]
    assert anchor.block_id == "sec-0/p-0"
    assert anchor.context_sentence == "Prior work exists [1]."


def test_block_content_is_ordered_inline_nodes():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    block = doc.sections[0].blocks[0]
    text = "".join(n.text if n.kind == "text" else "[CIT]" for n in block.content)
    assert text == "Prior work exists [CIT]. We extend it."


def test_mapped_document_is_consistent():
    doc = map_tei_to_document(MINIMAL, "tiny.pdf")
    assert validate_document(doc) == []


def test_marker_with_unknown_target_stays_as_text_with_warning():
    broken = MINIMAL.replace('target="#b0"', 'target="#b99"')
    doc = map_tei_to_document(broken, "tiny.pdf")
    assert doc.citations == []
    block = doc.sections[0].blocks[0]
    text = "".join(n.text for n in block.content if n.kind == "text")
    assert "[1]" in text  # the literal marker text is preserved
    assert any("[1]" in w and "no matching reference" in w for w in doc.parse_report.warnings)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_tei_mapper_body.py -v`
Expected: FAIL — sections/citations are empty (stub `_map_body`).

- [ ] **Step 3: Implement the body mapper**

In `backend/app/parser/tei_mapper.py`, replace the `_map_body` stub with:

```python
def _map_body(root, biblid_to_refid):
    sections: list[Section] = []
    citations: list[InTextCitation] = []
    warnings: list[str] = []
    counter = itertools.count()

    body = root.find(".//tei:text/tei:body", NS)
    if body is None:
        return sections, citations, ["TEI has no body — no sections extracted"]

    for si, div in enumerate(body.findall("tei:div", NS)):
        sec_id = f"sec-{si}"
        head = div.find("tei:head", NS)
        blocks: list[Block] = []
        for pi, p in enumerate(div.findall("tei:p", NS)):
            block_id = f"{sec_id}/p-{pi}"
            nodes = []
            # With segmentSentences=1, paragraphs contain <s> sentence elements;
            # fall back to the paragraph itself (context = whole paragraph).
            units = p.findall("tei:s", NS) or [p]
            for i, unit in enumerate(units):
                if i > 0:
                    nodes.append(TextRun(text=" "))
                context = _text(unit)
                nodes.extend(
                    _inline_nodes(
                        unit, context, block_id, biblid_to_refid, citations, counter, warnings
                    )
                )
            blocks.append(Block(id=block_id, content=_merge_text_runs(nodes)))
        if blocks or head is not None:
            sections.append(Section(id=sec_id, heading=_text(head), level=1, blocks=blocks))

    return sections, citations, warnings


def _inline_nodes(el, context, block_id, biblid_to_refid, citations, counter, warnings):
    nodes = []
    if el.text:
        nodes.append(TextRun(text=el.text))
    for child in el:
        tag = etree.QName(child).localname
        if tag == "ref" and child.get("type") == "bibr":
            target = (child.get("target") or "").lstrip("#")
            ref_id = biblid_to_refid.get(target)
            label = "".join(child.itertext())
            if ref_id is not None:
                cit_id = f"cit-{next(counter)}"
                citations.append(
                    InTextCitation(
                        id=cit_id,
                        reference_ids=[ref_id],
                        block_id=block_id,
                        context_sentence=context,
                    )
                )
                nodes.append(CitationNode(citation_id=cit_id))
            else:
                warnings.append(
                    f"in-text marker '{label}' in {block_id} has no matching reference entry"
                )
                nodes.append(TextRun(text=label))
        else:
            # formulas, emphasis, non-bibliographic refs: flatten to text (text-only scope)
            flattened = "".join(child.itertext())
            if flattened:
                nodes.append(TextRun(text=flattened))
        if child.tail:
            nodes.append(TextRun(text=child.tail))
    return nodes


def _merge_text_runs(nodes):
    merged = []
    for node in nodes:
        if merged and isinstance(node, TextRun) and isinstance(merged[-1], TextRun):
            merged[-1] = TextRun(text=merged[-1].text + node.text)
        else:
            merged.append(node)
    return [n for n in merged if not (isinstance(n, TextRun) and n.text == "")]
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_tei_mapper_body.py -v`
Expected: `5 passed`

- [ ] **Step 5: Write the recorded-fixture smoke tests**

`backend/tests/test_tei_mapper_fixtures.py`:

```python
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
```

- [ ] **Step 6: Run the smoke tests**

Run: `cd backend && uv run pytest tests/test_tei_mapper_fixtures.py -v`
Expected: `2 passed` (one per recorded fixture). If a structural assertion fails, inspect the recorded TEI — GROBID's real output is the spec here; adjust the mapper (not the assertion) unless the assertion's threshold is simply wrong for that paper.

- [ ] **Step 7: Commit**

```bash
git add backend/app/parser/tei_mapper.py backend/tests/test_tei_mapper_body.py backend/tests/test_tei_mapper_fixtures.py
git commit -m "feat: TEI->IR body mapping — inline nodes, citation anchors, context sentences"
```

---

### Task 12: Completeness checks (TDD)

**Files:**
- Create: `backend/app/parser/completeness.py`
- Test: `backend/tests/test_completeness.py`

Completeness is unprovable, so we detect inconsistencies and surface them (SYSTEM_DESIGN §3.1): (1) references never cited, (2) numeric markers beyond the reference count, (3) citation-marker patterns left in plain text (i.e., GROBID didn't tag them). Checks 2 and 3 overlap intentionally — different messages for different failure readings.

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_completeness.py`:

```python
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_completeness.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.parser.completeness'`

- [ ] **Step 3: Write the implementation**

`backend/app/parser/completeness.py`:

```python
"""Deterministic completeness checks (SYSTEM_DESIGN §3.1).

We cannot prove the parse is complete; we detect inconsistencies and surface
them in the ParseReport instead of claiming a clean parse.
"""

import re

from app.ir.models import Document, TextRun

NUMERIC_MARKER = re.compile(r"\[(\d{1,3}(?:\s*[,;–-]\s*\d{1,3})*)\]")
AUTHOR_YEAR_MARKER = re.compile(
    r"\(\s*[A-Z][\w'’-]+"  # leading author surname
    r"(?:\s+et\s+al\.?|\s+(?:and|&)\s+[A-Z][\w'’-]+)?"  # 'et al.' / second author
    r",?\s+(?:19|20)\d{2}[a-z]?\s*\)"  # year
)


def run_completeness_checks(doc: Document) -> tuple[list[str], list[str]]:
    """Returns (warnings, suspected_missing) for the ParseReport."""
    warnings = _check_uncited_references(doc)
    suspected = _check_marker_overflow(doc) + _check_untagged_markers(doc)
    return warnings, suspected


def _plain_text_runs(doc: Document):
    for section in doc.sections:
        for block in section.blocks:
            for node in block.content:
                if isinstance(node, TextRun):
                    yield block.id, node.text


def _check_uncited_references(doc: Document) -> list[str]:
    cited = {rid for c in doc.citations for rid in c.reference_ids}
    return [
        f"reference {r.id} appears in the bibliography but is never cited in the body"
        for r in doc.references
        if r.id not in cited
    ]


def _check_marker_overflow(doc: Document) -> list[str]:
    n_refs = len(doc.references)
    out = []
    for block_id, text in _plain_text_runs(doc):
        for match in NUMERIC_MARKER.finditer(text):
            for number in (int(x) for x in re.findall(r"\d{1,3}", match.group(1))):
                if number > n_refs:
                    out.append(
                        f"{block_id}: body cites [{number}] but the "
                        f"reference list has {n_refs} entries"
                    )
    return out


def _check_untagged_markers(doc: Document) -> list[str]:
    out = []
    for block_id, text in _plain_text_runs(doc):
        for pattern in (NUMERIC_MARKER, AUTHOR_YEAR_MARKER):
            for match in pattern.finditer(text):
                out.append(
                    f"{block_id}: possible citation marker {match.group(0)!r} "
                    "was not linked to any reference"
                )
    return out
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_completeness.py -v`
Expected: `5 passed`

- [ ] **Step 5: Commit**

```bash
git add backend/app/parser/completeness.py backend/tests/test_completeness.py
git commit -m "feat: deterministic completeness checks for the ParseReport"
```

---

### Task 13: Parse pipeline assembly + gated integration test

**Files:**
- Create: `backend/app/parser/pipeline.py`
- Test: `backend/tests/test_pipeline.py`
- Test: `backend/tests/test_integration_grobid.py`

Glues Tasks 8–12: PDF bytes → GROBID → mapper → completeness checks → ParseReport totals. The integration test needs the GROBID container and network; it auto-skips otherwise.

- [ ] **Step 1: Write the failing unit test**

`backend/tests/test_pipeline.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_pipeline.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.parser.pipeline'`

- [ ] **Step 3: Write the implementation**

`backend/app/parser/pipeline.py`:

```python
"""Parse stage: PDF bytes -> IR Document with an honest ParseReport.

Deterministic end to end (no LLM, no resolution — those are separate stages).
"""

from app.config import Settings
from app.ir.models import Document
from app.parser.completeness import run_completeness_checks
from app.parser.grobid import process_fulltext
from app.parser.tei_mapper import map_tei_to_document

LOW_CONFIDENCE_THRESHOLD = 0.67  # below = flagged for the (stretch) LLM validation stage


async def parse_pdf(pdf_bytes: bytes, filename: str, settings: Settings) -> Document:
    tei = await process_fulltext(pdf_bytes, filename, settings.grobid_url)
    doc = map_tei_to_document(tei, filename)

    warnings, suspected = run_completeness_checks(doc)
    report = doc.parse_report
    report.warnings.extend(warnings)
    report.suspected_missing.extend(suspected)
    report.unparseable_refs = [
        r.id for r in doc.references if r.parse_status == "unparseable"
    ]
    report.low_confidence_items = [
        r.id
        for r in doc.references
        if r.parse_status == "parsed" and r.parse_confidence < LOW_CONFIDENCE_THRESHOLD
    ]
    parsed = [r for r in doc.references if r.parse_status == "parsed"]
    report.overall_confidence = (
        sum(r.parse_confidence for r in parsed) / len(parsed) if parsed else 0.0
    )
    return doc
```

- [ ] **Step 4: Run test to verify it passes**

Run: `cd backend && uv run pytest tests/test_pipeline.py -v`
Expected: PASS

- [ ] **Step 5: Write the gated integration test**

`backend/tests/test_integration_grobid.py`:

```python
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
```

- [ ] **Step 6: Run the full suite**

Run: `cd backend && uv run pytest -v`
Expected: all tests pass; the integration test passes if GROBID is up, otherwise shows `SKIPPED (GROBID container not running)`.

- [ ] **Step 7: Lint everything**

Run: `cd backend && uv run ruff check .`
Expected: `All checks passed!`

- [ ] **Step 8: Commit**

```bash
git add backend/app/parser/pipeline.py backend/tests/test_pipeline.py backend/tests/test_integration_grobid.py
git commit -m "feat: parse pipeline — PDF to IR with honest ParseReport"
```

---

## Done criteria for Plan 1

- `uv run pytest` in `backend/` is fully green with no network and no GROBID (integration test skipped).
- With `docker compose up -d grobid`, the integration test passes on a real arXiv PDF.
- The mapped IR for both recorded fixtures (numbered + author-year styles) passes `validate_document` with zero violations.
- Rendering the same IR as IEEE vs APA produces correctly numbered / author-year labels purely via citeproc.

**Next:** write Plan 2 (spec Phases 3–4: resolve + WorkCache, store, API, upload/parse-view UI) grounded in the real fixture data this plan produced.

---

## Plan 1 outcome (2026-06-10) — COMPLETE

All 13 tasks implemented, each spec- and quality-reviewed; final whole-system review passed.
Suite: 40 passed (incl. live-GROBID integration test on a real arXiv PDF). Frontend builds.
Both recorded fixtures map to consistent IR (0 validator violations) and render via citeproc
as IEEE and APA.

### Beyond-plan improvements landed during review loops
- `render_document` refuses inconsistent IR (`InconsistentDocumentError`) — validate-before-render.
- GROBID 204 ("no extractable content") handled with a distinct message + test.
- Multi-target markers (`target="#b1 #b2"`) supported with order-preserving dedup.
- Empty `<title/>` no longer counts as a title (was inflating parse_confidence).
- Marker-count reconciliation: bibr markers outside mapped body prose (abstract/footnotes)
  surface as a ParseReport warning — anchor-or-warning invariant holds (59/59, 93/93).
- citeproc-py 0.9.3 IEEE bug (cite() returns ''): fallback builds "[n]" from citeproc's own
  numbering — document in README known limitations.

### Tech-debt register for Plans 2–4
1. **Uncited-reference bibliography policy — DECIDED 2026-06-10 (Warren):** the export
   includes EVERY reference parsed from the paper, cited or not — nothing the source PDF
   had is dropped. The in-app rendered bibliography stays cited-only (CSL semantics);
   uncited entries keep surfacing as ParseReport warnings. Implement in Plan 4 export.
2. Resolve stage (Plan 2) should be allowed to correct GROBID author misparses
   (e.g. "Andrew M. Dai" → wrong family/given split renders "(Andrew et al., 2015)").
3. ParseReport warning text for odd multi-cites is shown verbatim in the Plan 2 parse view —
   consider light message cleanup there.
4. Integration test could also skip when arXiv (not just GROBID) is unreachable.
5. Validator: duplicate block ids silently dedupe; "more than one place" message lacks
   block ids — revisit when the Plan 4 citation guard consumes the validator.
6. `Settings.env_file` is cwd-relative (fine for `cd backend` workflows); anchor it
   absolutely when Plan 4 dockerizes.
7. `httpx2` dev dep is load-bearing despite zero imports (starlette.testclient auto-detects
   it) — commented in pyproject so it doesn't get "cleaned up".

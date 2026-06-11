# Plan 3 — Peer Review Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Grounded peer review — extract claims from the parsed paper, verify cited claims against real OpenAlex/S2 abstracts, suggest real sources for uncited claims, surface findings in the UI — plus the chores queued from Plan 2 (style validation, logging, resolve parallelization + progress, UI redesign).

**Architecture:** Deterministic review pipeline (code owns sequencing) with three narrow, schema-validated Claude steps injected as callables: `extract_claims`, `assess_relevance`, `verify_claim`. Evidence comes only from `fetch_work`/`search_external` (WorkCache-backed); judgments cache in the new ClaimVerificationCache keyed by `(claim_fingerprint, external_id)`. Review runs as a background job with status polling, mirroring the parse/resolve job pattern. `classify_intent` and text-drafting steps are deferred to Plan 4 where the command router uses them.

**Tech Stack:** FastAPI + Pydantic + SQLite (existing), `anthropic` SDK (new dependency, forced tool-use for typed JSON output), Vite + React + TS frontend.

**Conventions for every task (same as Plans 1–2):**
- Backend commands run from `/Users/warrenliu/Warren/Github/paper-improvement-agent/backend` (the venv lives there — running pytest from the repo root uses a stale venv and produces meaningless failures). Use absolute paths; do not `cd` if already there.
- Frontend commands run from `/Users/warrenliu/Warren/Github/paper-improvement-agent/frontend`.
- `uv run pytest` for tests, `uv add <pkg>` for dependencies.
- StrEnum for status-like fields in code; plain strings on the wire/DB. Pydantic discriminator fields stay `Literal`.
- Never use `curl` (denied by permission rules); use `uv run python -c "import httpx; ..."` for ad-hoc HTTP checks.
- Commit after each task; we work directly on `main`.

---

### Task 1: Style param validation (400 instead of 500)

`GET /api/papers/{id}?style=bogus` currently crashes citeproc → 500. Validate against the styles we actually support.

**Files:**
- Modify: `backend/app/references/render.py` (add `SUPPORTED_STYLES`)
- Modify: `backend/app/api/papers.py` (validate in `get_paper`)
- Test: `backend/tests/test_api.py` (add test)

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_api.py` (it already has a TestClient fixture pattern with fake clients — reuse the existing fixture; the test needs a paper id, but validation must fire *before* the 404 lookup so any id works):

```python
def test_get_paper_rejects_unknown_style(client):
    resp = client.get("/api/papers/nonexistent?style=bogus")
    assert resp.status_code == 400
    assert "bogus" in resp.json()["detail"]
```

(If the existing fixture is named differently, match it — read the top of `tests/test_api.py` first.)

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_api.py::test_get_paper_rejects_unknown_style -v`
Expected: FAIL (404 or 500, not 400)

- [ ] **Step 3: Implement**

In `backend/app/references/render.py`, add near the top (after imports):

```python
# The styles the product offers. citeproc-py-styles ships thousands, but only
# these are exercised by tests and the UI picker; anything else 400s honestly.
SUPPORTED_STYLES = ("ieee", "apa", "vancouver")
```

In `backend/app/api/papers.py`, import it and validate **before** the store lookup:

```python
from app.references.render import SUPPORTED_STYLES
```

At the top of `get_paper`:

```python
if style not in SUPPORTED_STYLES:
    raise HTTPException(
        status_code=400,
        detail=f"unsupported style {style!r}; supported: {', '.join(SUPPORTED_STYLES)}",
    )
```

- [ ] **Step 4: Run the full backend suite**

Run: `uv run pytest`
Expected: all pass (90 existing + 1 new)

- [ ] **Step 5: Commit**

```bash
git add backend/app/references/render.py backend/app/api/papers.py backend/tests/test_api.py
git commit -m "fix: unknown citation style returns 400, not 500"
```

---

### Task 2: Backend logging baseline

No logs today — background-job failures are invisible outside the DB row. Add stdlib logging: one `basicConfig` in the app factory, `logger.info/exception` at the pipeline seams.

**Files:**
- Modify: `backend/app/main.py`
- Modify: `backend/app/api/papers.py`
- Test: `backend/tests/test_api.py`

- [ ] **Step 1: Write the failing test**

```python
def test_process_paper_logs_lifecycle(client, caplog):
    import logging
    with caplog.at_level(logging.INFO, logger="app.api.papers"):
        # reuse the existing upload helper/fixture from this file to upload a fixture PDF
        # (TestClient runs the background task before returning)
        ...existing upload call...
    messages = " ".join(r.message for r in caplog.records)
    assert "parse" in messages.lower()
```

Adapt the upload call to whatever helper `tests/test_api.py` already uses for the happy-path upload test (it stubs GROBID + external clients). Keep the assertion loose — the test pins "lifecycle events are logged," not exact wording.

- [ ] **Step 2: Run test to verify it fails**

Run: `uv run pytest tests/test_api.py::test_process_paper_logs_lifecycle -v`
Expected: FAIL (no log records)

- [ ] **Step 3: Implement**

`backend/app/main.py` — add at module top:

```python
import logging
```

First line inside `create_app`:

```python
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s"
)
```

`backend/app/api/papers.py` — add:

```python
import logging

logger = logging.getLogger(__name__)
```

In `process_paper`, instrument the stages:

```python
async def process_paper(paper_id: str, pdf_bytes: bytes, filename: str, state) -> None:
    papers = state.papers
    try:
        logger.info("parse started paper=%s file=%s bytes=%d", paper_id, filename, len(pdf_bytes))
        doc = await parse_pdf(pdf_bytes, filename, state.settings)
        logger.info(
            "parse done paper=%s sections=%d refs=%d warnings=%d",
            paper_id, len(doc.sections), len(doc.references), len(doc.parse_report.warnings),
        )
        papers.save_ir(paper_id, doc)
        papers.set_status(paper_id, PaperStatus.RESOLVING)
        await resolve_references(doc, state.openalex, state.s2, state.work_cache, state.resolution_cache)
        resolved = sum(1 for r in doc.references if r.resolution.status == "resolved")
        logger.info("resolve done paper=%s resolved=%d/%d", paper_id, resolved, len(doc.references))
        papers.save_ir(paper_id, doc)
        papers.set_status(paper_id, PaperStatus.READY)
    except GrobidError as exc:
        logger.exception("parse failed paper=%s", paper_id)
        papers.set_status(paper_id, PaperStatus.FAILED, error=str(exc))
    except Exception as exc:  # noqa: BLE001 — surfaced honestly, never stuck in "parsing"
        logger.exception("processing failed paper=%s", paper_id)
        papers.set_status(paper_id, PaperStatus.FAILED, error=f"unexpected error: {exc}")
```

(Note: Task 3 changes the `resolve_references` call signature — if Task 3 already landed, keep its `progress_cb` argument.)

- [ ] **Step 4: Run the full backend suite**

Run: `uv run pytest`
Expected: all pass

- [ ] **Step 5: Commit**

```bash
git add backend/app/main.py backend/app/api/papers.py backend/tests/test_api.py
git commit -m "feat: baseline logging for the parse/resolve lifecycle"
```

---

### Task 3: Parallel resolve with persisted progress

Resolve is sequential (~35s for 40 refs). Parallelize with a semaphore (rate limiters already serialize the actual HTTP calls safely — `RateLimiter` holds an `asyncio.Lock`, and `ResolutionCache.put` is an upsert, so concurrent duplicate fingerprints are benign). Report progress through a callback persisted to new `papers.progress_done/progress_total` columns and exposed by the API.

**Files:**
- Modify: `backend/app/external/resolve.py` (parallel + `progress_cb`)
- Modify: `backend/app/store/db.py` (columns + `_ensure_column` migration helper)
- Modify: `backend/app/store/papers.py` (`set_progress`, record fields)
- Modify: `backend/app/api/papers.py` (wire callback; response fields)
- Test: `backend/tests/test_resolve.py`, `backend/tests/test_store.py`, `backend/tests/test_api.py` (match existing test-file names — read `backend/tests/` first and put tests where the module's existing tests live)

- [ ] **Step 1: Write the failing tests**

Resolve-level (in the file that already tests `resolve_references`, using its existing fake clients/caches):

```python
async def test_resolve_reports_progress_and_completes_all(make_doc, fake_clients, caches):
    doc = make_doc(n_refs=5)  # use/adapt this file's existing doc-building helper
    seen = []
    await resolve_references(
        doc, *fake_clients, *caches, progress_cb=lambda done, total: seen.append((done, total))
    )
    assert seen[-1] == (5, 5)
    assert len(seen) == 5
    assert all(r.resolution.status != "pending" for r in doc.references)
```

Store-level:

```python
def test_set_progress_roundtrip(store):
    store.create("p1", "f.pdf")
    store.set_progress("p1", 3, 10)
    rec = store.get("p1")
    assert (rec.progress_done, rec.progress_total) == (3, 10)
```

API-level: assert the GET response includes `progress_done`/`progress_total` keys (null is fine when not resolving).

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/ -k "progress" -v`
Expected: FAIL (unexpected keyword `progress_cb`, missing column, missing fields)

- [ ] **Step 3: Implement — db.py**

Add to `backend/app/store/db.py`:

```python
def _ensure_column(conn: sqlite3.Connection, table: str, column: str, decl: str) -> None:
    """Tiny forward-only migration: dev DBs predate newly added columns."""
    cols = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    if column not in cols:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")
```

In `connect()`, after `executescript(SCHEMA)`:

```python
_ensure_column(conn, "papers", "progress_done", "INTEGER")
_ensure_column(conn, "papers", "progress_total", "INTEGER")
```

Also add the two columns to the `papers` CREATE TABLE in `SCHEMA` (fresh DBs get them directly).

- [ ] **Step 4: Implement — papers.py (store)**

`PaperRecord` gains:

```python
    progress_done: int | None = None
    progress_total: int | None = None
```

`PaperStore.get` selects and fills them. New method (same rowcount-guard pattern as `set_status`):

```python
    def set_progress(self, paper_id: str, done: int, total: int) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE papers SET progress_done = ?, progress_total = ? WHERE id = ?",
                (done, total, paper_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"set_progress: no paper with id {paper_id!r}")
```

- [ ] **Step 5: Implement — resolve.py**

```python
import asyncio
from typing import Callable

MAX_CONCURRENT_RESOLVES = 8


async def resolve_references(
    doc: Document,
    openalex,
    s2,
    work_cache: WorkCache,
    resolution_cache: ResolutionCache,
    progress_cb: Callable[[int, int], None] | None = None,
) -> None:
    total = len(doc.references)
    done = 0
    sem = asyncio.Semaphore(MAX_CONCURRENT_RESOLVES)

    async def worker(ref: Reference) -> None:
        nonlocal done
        if ref.parse_status != "parsed":
            ref.resolution.status = ResolutionStatus.UNRESOLVED
        else:
            try:
                async with sem:
                    await _resolve_one(ref, openalex, s2, work_cache, resolution_cache)
            except Exception:  # noqa: BLE001 — one bad ref must not abort the rest
                ref.resolution.status = ResolutionStatus.UNRESOLVED
        done += 1
        if progress_cb is not None:
            progress_cb(done, total)

    await asyncio.gather(*(worker(ref) for ref in doc.references))
```

`_resolve_one` and everything below it are unchanged.

- [ ] **Step 6: Implement — API wiring**

In `process_paper` (`backend/app/api/papers.py`), pass the callback and seed progress when resolving starts:

```python
        papers.set_status(paper_id, PaperStatus.RESOLVING)
        papers.set_progress(paper_id, 0, len(doc.references))
        await resolve_references(
            doc, state.openalex, state.s2, state.work_cache, state.resolution_cache,
            progress_cb=lambda done, total: papers.set_progress(paper_id, done, total),
        )
```

`PaperResponse` gains:

```python
    progress_done: int | None = None
    progress_total: int | None = None
```

and `get_paper` passes `progress_done=record.progress_done, progress_total=record.progress_total`.

- [ ] **Step 7: Run the full backend suite**

Run: `uv run pytest`
Expected: all pass. The old sequential-order resolve tests may assume call order — fix any that assert exact client-call sequence across refs (per-ref behavior is unchanged; only inter-ref ordering became concurrent).

- [ ] **Step 8: Commit**

```bash
git add backend/app/external/resolve.py backend/app/store/db.py backend/app/store/papers.py backend/app/api/papers.py backend/tests/
git commit -m "feat: parallel reference resolution with persisted progress"
```

---

### Task 4: Frontend resolve progress bar

**Files:**
- Modify: `frontend/src/api/types.ts` (progress fields)
- Modify: `frontend/src/App.tsx` (processing screen)

- [ ] **Step 1: Types**

In `PaperResponse` (`types.ts`):

```ts
  progress_done?: number | null
  progress_total?: number | null
```

- [ ] **Step 2: Processing screen**

Replace the processing branch's `<p className="status">…</p>` in `App.tsx` with:

```tsx
          <div className="status">
            {response?.status === 'resolving' ? (
              <>
                <p>
                  Resolving references against OpenAlex / Semantic Scholar…
                  {response.progress_total ? (
                    <strong>
                      {' '}{response.progress_done ?? 0}/{response.progress_total}
                    </strong>
                  ) : null}
                </p>
                <progress
                  value={response.progress_done ?? 0}
                  max={response.progress_total || 1}
                />
              </>
            ) : (
              <p>Parsing PDF with GROBID…</p>
            )}
          </div>
```

- [ ] **Step 3: Verify**

Run: `npm run build` (from `frontend/`)
Expected: clean TypeScript build.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/api/types.ts frontend/src/App.tsx
git commit -m "feat: live progress while references resolve"
```

---

### Task 5: Claude client (typed JSON via forced tool use)

One narrow wrapper: `complete_json(system, user, output_model) -> validated pydantic instance`. Forced tool-use means the model *must* emit JSON matching our schema — validation failures raise, no prose parsing.

**Files:**
- Modify: `backend/pyproject.toml` (via `uv add anthropic`)
- Modify: `backend/app/config.py` (model name setting)
- Create: `backend/app/agent/__init__.py` (empty)
- Create: `backend/app/agent/claude.py`
- Test: `backend/tests/test_claude.py`

- [ ] **Step 1: Add the dependency**

Run: `uv add anthropic`
Expected: pyproject + uv.lock updated.

- [ ] **Step 2: Write the failing tests**

`backend/tests/test_claude.py`:

```python
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from app.agent.claude import ClaudeClient, ClaudeError


class Shape(BaseModel):
    name: str
    sides: int


class FakeMessages:
    def __init__(self, content):
        self._content = content
        self.kwargs = None

    async def create(self, **kwargs):
        self.kwargs = kwargs
        return SimpleNamespace(content=self._content)


def make_client(content):
    fake = SimpleNamespace(messages=FakeMessages(content))
    return ClaudeClient(api_key="k", model="m", client=fake), fake


async def test_complete_json_parses_forced_tool_use():
    block = SimpleNamespace(type="tool_use", input={"name": "triangle", "sides": 3})
    client, fake = make_client([block])
    result = await client.complete_json(system="s", user="u", output_model=Shape)
    assert result == Shape(name="triangle", sides=3)
    assert fake.messages.kwargs["tool_choice"] == {"type": "tool", "name": "emit"}
    assert fake.messages.kwargs["tools"][0]["input_schema"] == Shape.model_json_schema()


async def test_complete_json_raises_without_tool_use():
    client, _ = make_client([SimpleNamespace(type="text", text="sorry")])
    with pytest.raises(ClaudeError):
        await client.complete_json(system="s", user="u", output_model=Shape)
```

- [ ] **Step 3: Run tests to verify they fail**

Run: `uv run pytest tests/test_claude.py -v`
Expected: FAIL (module not found)

- [ ] **Step 4: Implement**

`backend/app/agent/claude.py`:

```python
"""Claude client: narrow typed steps (SYSTEM_DESIGN §4.1).

One method — complete_json — forces a tool call whose input schema is the
pydantic output model, so every LLM step is schema-validated at the boundary.
Claude never chooses control flow; callers own sequencing.
"""

from typing import TypeVar

import anthropic
from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class ClaudeError(Exception):
    """The API response did not contain the forced tool call."""


class ClaudeClient:
    def __init__(self, api_key: str, model: str, client=None):
        self._client = client or anthropic.AsyncAnthropic(api_key=api_key)
        self._model = model

    async def complete_json(
        self, *, system: str, user: str, output_model: type[T], max_tokens: int = 2048
    ) -> T:
        response = await self._client.messages.create(
            model=self._model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": user}],
            tools=[
                {
                    "name": "emit",
                    "description": "Emit the structured result.",
                    "input_schema": output_model.model_json_schema(),
                }
            ],
            tool_choice={"type": "tool", "name": "emit"},
        )
        for block in response.content:
            if block.type == "tool_use":
                return output_model.model_validate(block.input)
        raise ClaudeError("no tool_use block in Claude response")
```

`backend/app/config.py` — add a field:

```python
    anthropic_model: str = "claude-sonnet-4-6"
```

Append to `.env.example` (repo root):

```
# Optional: override the Claude model used for review/edit steps
ANTHROPIC_MODEL=claude-sonnet-4-6
```

- [ ] **Step 5: Run tests**

Run: `uv run pytest tests/test_claude.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add backend/pyproject.toml backend/uv.lock backend/app/agent/ backend/app/config.py backend/tests/test_claude.py .env.example
git commit -m "feat: Claude client with schema-forced typed JSON output"
```

---

### Task 6: Agent data model + the three LLM review steps

Typed contracts (SYSTEM_DESIGN §4.2) and the prompt-owning step functions. Steps take the ClaudeClient as their first argument; `claude_steps()` packages them into an injectable container so the pipeline is testable with fakes.

**Files:**
- Create: `backend/app/agent/models.py`
- Create: `backend/app/agent/steps.py`
- Test: `backend/tests/test_steps.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_steps.py`:

```python
from app.agent.models import (
    Claim,
    ClaimExtraction,
    RelevanceAssessment,
    VerificationResult,
    Verdict,
)
from app.agent.steps import assess_relevance, claude_steps, extract_claims, verify_claim
from app.external.models import SearchMethod, Work
from app.ir.models import ExternalSource


class FakeClaude:
    """Queue of pre-built outputs; records every call for prompt assertions."""

    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def complete_json(self, *, system, user, output_model, max_tokens=2048):
        self.calls.append({"system": system, "user": user, "output_model": output_model})
        return self.outputs.pop(0)


def make_work(**over):
    base = dict(
        external_id="https://openalex.org/W1",
        source=ExternalSource.OPENALEX,
        title="Attention Is All You Need",
        authors=["Vaswani"],
        year=2017,
        url="https://doi.org/10/x",
        abstract="We propose the Transformer based solely on attention.",
        method=SearchMethod.KEYWORD,
    )
    base.update(over)
    return Work(**base)


async def test_extract_claims_prompt_carries_blocks_and_returns_claims():
    expected = [Claim(block_id="sec-1/p-1", text="X is true", has_citation=True, reference_ids=["ref-2"])]
    claude = FakeClaude([ClaimExtraction(claims=expected)])
    claims = await extract_claims(claude, "Introduction", [("sec-1/p-1", "X is true [cites: ref-2].")])
    assert claims == expected
    call = claude.calls[0]
    assert "sec-1/p-1" in call["user"] and "X is true" in call["user"]
    assert call["output_model"] is ClaimExtraction


async def test_verify_claim_prompt_contains_claim_and_abstract_only_rule():
    claude = FakeClaude([VerificationResult(verdict=Verdict.SUPPORTED, evidence="quote")])
    work = make_work()
    result = await verify_claim(claude, "Transformers need no recurrence.", work)
    assert result.verdict == Verdict.SUPPORTED
    call = claude.calls[0]
    assert work.abstract in call["user"]
    assert "Transformers need no recurrence." in call["user"]
    assert "abstract" in call["system"].lower()  # abstract-only verification rule is stated


async def test_assess_relevance_prompt_lists_candidates():
    claude = FakeClaude([RelevanceAssessment(ranked_external_ids=["https://openalex.org/W1"], rationale="on-topic")])
    works = [make_work(), make_work(external_id="S2:abc", title="Unrelated", abstract=None)]
    out = await assess_relevance(claude, "claim text", works)
    assert out.ranked_external_ids == ["https://openalex.org/W1"]
    call = claude.calls[0]
    assert "https://openalex.org/W1" in call["user"] and "S2:abc" in call["user"]


def test_claude_steps_binds_client():
    steps = claude_steps(FakeClaude([]))
    assert callable(steps.extract_claims)
    assert callable(steps.assess_relevance)
    assert callable(steps.verify_claim)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_steps.py -v`
Expected: FAIL (modules missing)

- [ ] **Step 3: Implement — models**

`backend/app/agent/models.py`:

```python
"""Typed contracts for the agent layer (SYSTEM_DESIGN §4.2).

Findings are read-only review output: each is grounded in a real Work fetched
from an external API, or carries an explicit null source with an honest
message. `uncertain` verdicts surface as weak_support findings.
"""

from enum import StrEnum

from pydantic import BaseModel, Field

from app.external.models import Work


class Verdict(StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    UNCERTAIN = "uncertain"
    UNVERIFIABLE = "unverifiable"


class FindingType(StrEnum):
    MISSING_WORK = "missing_work"
    UNCITED_CLAIM = "uncited_claim"
    WEAK_SUPPORT = "weak_support"
    UNSUPPORTED = "unsupported"
    UNVERIFIABLE = "unverifiable"


class Claim(BaseModel):
    block_id: str
    text: str
    has_citation: bool = False
    reference_ids: list[str] = Field(default_factory=list)


class ClaimExtraction(BaseModel):
    claims: list[Claim] = Field(default_factory=list)


class RelevanceAssessment(BaseModel):
    ranked_external_ids: list[str] = Field(default_factory=list)
    rationale: str = ""


class VerificationResult(BaseModel):
    verdict: Verdict
    evidence: str = ""


class Finding(BaseModel):
    type: FindingType
    claim_text: str
    block_id: str | None = None
    message: str
    source: Work | None = None
    confidence: float | None = None


class ReviewStats(BaseModel):
    claims_total: int = 0
    cited_claims: int = 0
    uncited_claims: int = 0
    supported: int = 0


class ReviewResult(BaseModel):
    findings: list[Finding] = Field(default_factory=list)
    stats: ReviewStats = Field(default_factory=ReviewStats)
```

- [ ] **Step 4: Implement — steps**

`backend/app/agent/steps.py`:

```python
"""LLM step contracts: narrow, schema-validated Claude calls (SYSTEM_DESIGN §4.1).

Each step owns one prompt and one typed output. The review pipeline receives
these as injected callables (claude_steps), so pipeline tests use fakes — no
API key, no network. classify_intent and drafting steps arrive in Plan 4.
"""

from dataclasses import dataclass
from functools import partial
from typing import Awaitable, Callable

from app.agent.models import Claim, ClaimExtraction, RelevanceAssessment, VerificationResult
from app.external.models import Work

ABSTRACT_CHARS = 2000  # bound prompt size; abstracts beyond this add little signal

EXTRACT_SYSTEM = """You extract factual claims from research-paper prose for citation review.
A claim is a substantive factual assertion (a finding, a statement about prior work, a
quantitative statement) — not boilerplate, definitions, or the paper's own roadmap.
Copy claim text near-verbatim from the prose. Citation markers appear inline as
[cites: ref-1, ref-2]; a claim 'has_citation' only if such a marker is attached to it,
and reference_ids must copy those ids exactly. Never invent reference ids.
Return at most 8 claims per section — the most substantive ones."""

VERIFY_SYSTEM = """You verify whether a cited source supports a claim using ONLY the
source's title and abstract provided in the message. Never use outside knowledge of the
paper or topic. Verdicts:
- supported: the abstract clearly backs the claim (quote the supporting phrase as evidence)
- unsupported: the abstract contradicts the claim or covers it and clearly does not back it
- uncertain: the abstract is on-topic but does not settle the claim
- unverifiable: the abstract contains no information bearing on the claim
Evidence must quote or closely paraphrase the abstract — never invent content."""

ASSESS_SYSTEM = """You judge which candidate works are genuinely relevant supporting
sources for a claim, using only the titles and abstracts provided. Return the external ids
of relevant candidates, best first. Return an EMPTY list if none are genuinely relevant —
an empty list is the honest and correct answer for noisy search results."""


async def extract_claims(
    claude, section_heading: str, blocks: list[tuple[str, str]]
) -> list[Claim]:
    """blocks: (block_id, text) with citation markers rendered inline as [cites: ...]."""
    body = "\n\n".join(f'<block id="{bid}">\n{text}\n</block>' for bid, text in blocks)
    user = (
        f"Section: {section_heading or '(untitled)'}\n\n{body}\n\n"
        "Extract the substantive factual claims. block_id must be the id of the block "
        "containing the claim."
    )
    result = await claude.complete_json(
        system=EXTRACT_SYSTEM, user=user, output_model=ClaimExtraction
    )
    return result.claims


async def verify_claim(claude, claim_text: str, work: Work) -> VerificationResult:
    user = (
        f"Claim: {claim_text}\n\n"
        f"Source title: {work.title}\n"
        f"Source year: {work.year}\n"
        f"Source abstract:\n{(work.abstract or '')[:ABSTRACT_CHARS]}"
    )
    return await claude.complete_json(
        system=VERIFY_SYSTEM, user=user, output_model=VerificationResult
    )


async def assess_relevance(
    claude, claim_text: str, works: list[Work]
) -> RelevanceAssessment:
    candidates = "\n\n".join(
        f"external_id: {w.external_id}\ntitle: {w.title}\nyear: {w.year}\n"
        f"abstract: {(w.abstract or '(none)')[:500]}"
        for w in works
    )
    user = f"Claim: {claim_text}\n\nCandidate works:\n\n{candidates}"
    return await claude.complete_json(
        system=ASSESS_SYSTEM, user=user, output_model=RelevanceAssessment
    )


@dataclass
class ReviewSteps:
    """The pipeline's injected LLM dependency — swap for fakes in tests."""

    extract_claims: Callable[..., Awaitable[list[Claim]]]
    assess_relevance: Callable[..., Awaitable[RelevanceAssessment]]
    verify_claim: Callable[..., Awaitable[VerificationResult]]


def claude_steps(claude) -> ReviewSteps:
    return ReviewSteps(
        extract_claims=partial(extract_claims, claude),
        assess_relevance=partial(assess_relevance, claude),
        verify_claim=partial(verify_claim, claude),
    )
```

- [ ] **Step 5: Run tests**

Run: `uv run pytest tests/test_steps.py -v`
Expected: PASS

- [ ] **Step 6: Commit**

```bash
git add backend/app/agent/models.py backend/app/agent/steps.py backend/tests/test_steps.py
git commit -m "feat: agent data model and the three review LLM steps"
```

---

### Task 7: ClaimVerificationCache

Third cache (SYSTEM_DESIGN §2.1): a verdict is valid only for a (claim, work) *pair*. Fingerprint = normalized claim text (lowercase, whitespace-collapsed) — readable and debuggable, same philosophy as `reference_fingerprint`.

**Files:**
- Modify: `backend/app/store/db.py` (table in SCHEMA)
- Create: `backend/app/store/claim_cache.py`
- Test: `backend/tests/test_claim_cache.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_claim_cache.py`:

```python
from app.agent.models import Verdict
from app.store.claim_cache import ClaimVerificationCache, claim_fingerprint
from app.store.db import connect


def make_cache(tmp_path):
    return ClaimVerificationCache(connect(str(tmp_path / "t.db")))


def test_fingerprint_normalizes_case_and_whitespace():
    assert claim_fingerprint("  Foo   BAR\nbaz ") == "foo bar baz"


def test_roundtrip_and_pair_keying(tmp_path):
    cache = make_cache(tmp_path)
    fp = claim_fingerprint("claim A")
    cache.put(fp, "W1", Verdict.SUPPORTED, "quote", "model-x")
    hit = cache.get(fp, "W1")
    assert hit.verdict == Verdict.SUPPORTED and hit.evidence == "quote"
    assert cache.get(fp, "W2") is None          # same claim, different work
    assert cache.get("other", "W1") is None     # different claim, same work


def test_put_overwrites(tmp_path):
    cache = make_cache(tmp_path)
    cache.put("fp", "W1", Verdict.UNVERIFIABLE, "no abstract", "m")
    cache.put("fp", "W1", Verdict.SUPPORTED, "found it", "m")
    assert cache.get("fp", "W1").verdict == Verdict.SUPPORTED
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_claim_cache.py -v`
Expected: FAIL (module missing)

- [ ] **Step 3: Implement**

Add to `SCHEMA` in `backend/app/store/db.py`:

```sql
CREATE TABLE IF NOT EXISTS claim_verification_cache (
    claim_fingerprint TEXT NOT NULL,
    external_id       TEXT NOT NULL,
    verdict           TEXT NOT NULL,
    evidence          TEXT,
    model             TEXT,
    checked_at        TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (claim_fingerprint, external_id)
);
```

`backend/app/store/claim_cache.py`:

```python
"""Claim-verification cache, keyed by (claim_fingerprint, external_id).

A verdict only holds for the exact (claim, work) pair it was checked for
(SYSTEM_DESIGN §2.1). `unverifiable` is cached too; checked_at allows a later
re-check policy since abstract availability can change.
"""

import sqlite3

from pydantic import BaseModel

from app.agent.models import Verdict


def claim_fingerprint(text: str) -> str:
    """Readable stable identity for a claim: lowercase, whitespace-collapsed."""
    return " ".join(text.lower().split())


class CachedVerdict(BaseModel):
    verdict: Verdict
    evidence: str = ""


class ClaimVerificationCache:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def get(self, fingerprint: str, external_id: str) -> CachedVerdict | None:
        row = self._conn.execute(
            "SELECT verdict, evidence FROM claim_verification_cache "
            "WHERE claim_fingerprint = ? AND external_id = ?",
            (fingerprint, external_id),
        ).fetchone()
        if row is None:
            return None
        return CachedVerdict(verdict=row[0], evidence=row[1] or "")

    def put(
        self, fingerprint: str, external_id: str, verdict: Verdict, evidence: str, model: str
    ) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO claim_verification_cache "
                "(claim_fingerprint, external_id, verdict, evidence, model) "
                "VALUES (?, ?, ?, ?, ?) "
                "ON CONFLICT(claim_fingerprint, external_id) DO UPDATE SET "
                "verdict = excluded.verdict, evidence = excluded.evidence, "
                "model = excluded.model, checked_at = CURRENT_TIMESTAMP",
                (fingerprint, external_id, verdict, evidence, model),
            )
```

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_claim_cache.py -v`
Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add backend/app/store/db.py backend/app/store/claim_cache.py backend/tests/test_claim_cache.py
git commit -m "feat: ClaimVerificationCache keyed by (claim, work) pair"
```

---

### Task 8: fetch_work — by-id fetch through the WorkCache

Review needs `fetch_work(external_id)` (SYSTEM_DESIGN §4.1 tool catalog). Resolve already stores full Works (with abstracts) in WorkCache at resolve time, so this is usually a cache hit; the by-id API fetch is the fallback.

**Files:**
- Modify: `backend/app/external/openalex.py` (add `fetch_by_id`)
- Modify: `backend/app/external/semantic_scholar.py` (add `fetch_by_id`)
- Create: `backend/app/external/fetch.py`
- Test: `backend/tests/test_fetch_work.py` (respx for clients, fakes for fetch_work)

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_fetch_work.py` — follow the existing respx patterns in the OpenAlex/S2 client tests (read them first for the fixture-JSON shape):

```python
import httpx
import pytest
import respx

from app.external.fetch import fetch_work
from app.external.models import SearchMethod, Work
from app.external.openalex import OpenAlexClient
from app.external.semantic_scholar import SemanticScholarClient
from app.ir.models import ExternalSource


@respx.mock
async def test_openalex_fetch_by_id_strips_url_prefix():
    route = respx.get("https://api.openalex.org/works/W123").mock(
        return_value=httpx.Response(200, json={"id": "https://openalex.org/W123", "title": "T"})
    )
    client = OpenAlexClient(api_key="")
    work = await client.fetch_by_id("https://openalex.org/W123")
    assert route.called and work.title == "T"


@respx.mock
async def test_s2_fetch_by_id():
    respx.get("https://api.semanticscholar.org/graph/v1/paper/abc123").mock(
        return_value=httpx.Response(200, json={"paperId": "abc123", "title": "T2"})
    )
    client = SemanticScholarClient(api_key="")
    work = await client.fetch_by_id("abc123")
    assert work.title == "T2"


@respx.mock
async def test_fetch_by_id_404_returns_none():
    respx.get("https://api.openalex.org/works/W404").mock(return_value=httpx.Response(404))
    client = OpenAlexClient(api_key="")
    assert await client.fetch_by_id("W404") is None


class FakeWorkCache:
    def __init__(self):
        self.store = {}

    def get(self, key):
        return self.store.get(key)

    def put(self, key, work):
        self.store[key] = work


class FakeClient:
    def __init__(self, work=None):
        self.work = work
        self.calls = 0

    async def fetch_by_id(self, external_id):
        self.calls += 1
        return self.work


def make_work():
    return Work(
        external_id="W1", source=ExternalSource.OPENALEX, title="T",
        method=SearchMethod.KEYWORD,
    )


async def test_fetch_work_cache_hit_skips_network():
    cache = FakeWorkCache()
    cache.put("W1", make_work())
    client = FakeClient()
    work = await fetch_work("W1", ExternalSource.OPENALEX, client, FakeClient(), cache)
    assert work.title == "T" and client.calls == 0


async def test_fetch_work_miss_fetches_and_caches():
    cache = FakeWorkCache()
    client = FakeClient(work=make_work())
    work = await fetch_work("W1", ExternalSource.OPENALEX, client, FakeClient(), cache)
    assert work is not None and client.calls == 1
    assert cache.get("W1") is not None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_fetch_work.py -v`
Expected: FAIL

- [ ] **Step 3: Implement**

`OpenAlexClient` (mirror `fetch_by_doi`'s shape):

```python
    async def fetch_by_id(self, external_id: str) -> Work | None:
        short_id = external_id.rsplit("/", 1)[-1]  # accepts full OpenAlex URL or bare id
        try:
            data = await get_json(
                self._client,
                f"{self._base_url}/works/{short_id}",
                limiter=self._limiter,
                params=self._params(),
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        return _to_work(data)
```

`SemanticScholarClient`:

```python
    async def fetch_by_id(self, external_id: str) -> Work | None:
        try:
            data = await get_json(
                self._client,
                f"{self._base_url}/paper/{external_id}",
                limiter=self._limiter,
                params={"fields": FIELDS},
                headers=self._headers(),
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        return _to_work(data)
```

`backend/app/external/fetch.py`:

```python
"""fetch_work: by-id lookup through the WorkCache (SYSTEM_DESIGN §4.1).

Resolve already cached full Works (metadata + abstract) under their external
ids, so review's evidence fetches are usually cache hits; the live by-id fetch
covers evictions and records resolved in earlier runs.
"""

from app.external.models import Work
from app.ir.models import ExternalSource


async def fetch_work(
    external_id: str, source: ExternalSource | None, openalex, s2, work_cache
) -> Work | None:
    cached = work_cache.get(external_id)
    if cached is not None:
        return cached
    client = s2 if source == ExternalSource.SEMANTIC_SCHOLAR else openalex
    work = await client.fetch_by_id(external_id)
    if work is not None:
        work_cache.put(external_id, work)
    return work
```

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_fetch_work.py -v`
Expected: PASS. Then `uv run pytest` — all pass.

- [ ] **Step 5: Commit**

```bash
git add backend/app/external/ backend/tests/test_fetch_work.py
git commit -m "feat: fetch_work by external id through the WorkCache"
```

---

### Task 9: Review pipeline

Deterministic control flow (SYSTEM_DESIGN §4): per-section claim extraction, then per-claim fan-out with bounded concurrency. Cited → fetch_work + verify_claim (through ClaimVerificationCache). Uncited → search + assess_relevance. Every finding carries a real Work or an explicit null + honest message. `supported` verdicts produce **no** finding — they count in stats.

**Files:**
- Create: `backend/app/agent/review.py`
- Test: `backend/tests/test_review.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_review.py`:

```python
from app.agent.models import (
    Claim,
    FindingType,
    RelevanceAssessment,
    VerificationResult,
    Verdict,
)
from app.agent.review import review_paper
from app.agent.steps import ReviewSteps
from app.external.models import SearchMethod, Work
from app.ir.models import (
    Block,
    CitationNode,
    Document,
    DocumentMetadata,
    ExternalSource,
    InTextCitation,
    Reference,
    Resolution,
    ResolutionStatus,
    Section,
    TextRun,
)
from app.store.claim_cache import ClaimVerificationCache, claim_fingerprint
from app.store.db import connect


def make_doc(resolved=True):
    """One section, one block, one cited ref (ref-1) + the prose for an uncited claim."""
    resolution = Resolution(
        status=ResolutionStatus.RESOLVED if resolved else ResolutionStatus.UNRESOLVED,
        source=ExternalSource.OPENALEX if resolved else None,
        matched_id="W1" if resolved else None,
        url="https://example.org/w1" if resolved else None,
        match_confidence=0.9 if resolved else None,
    )
    return Document(
        metadata=DocumentMetadata(title="P"),
        sections=[
            Section(
                id="sec-1",
                heading="Intro",
                blocks=[
                    Block(
                        id="sec-1/p-1",
                        content=[
                            TextRun(text="Cited claim text "),
                            CitationNode(citation_id="cit-1"),
                            TextRun(text=". Uncited claim text."),
                        ],
                    )
                ],
            )
        ],
        references=[Reference(id="ref-1", raw_string="raw", csl={"title": "T"}, resolution=resolution)],
        citations=[
            InTextCitation(
                id="cit-1", reference_ids=["ref-1"], block_id="sec-1/p-1",
                context_sentence="Cited claim text",
            )
        ],
    )


def make_work(external_id="W1", abstract="Relevant abstract."):
    return Work(
        external_id=external_id, source=ExternalSource.OPENALEX, title="T",
        abstract=abstract, method=SearchMethod.KEYWORD, url="https://example.org/w1",
    )


class FakeSearchClient:
    def __init__(self, works):
        self.works = works
        self.queries = []

    async def search(self, query, **kw):
        self.queries.append(query)
        return self.works

    async def fetch_by_id(self, external_id):
        return None


def make_steps(claims, verdict=Verdict.SUPPORTED, ranked=None):
    calls = {"verify": 0, "assess": 0}

    async def extract(heading, blocks):
        return claims

    async def verify(claim_text, work):
        calls["verify"] += 1
        return VerificationResult(verdict=verdict, evidence="ev")

    async def assess(claim_text, works):
        calls["assess"] += 1
        return RelevanceAssessment(
            ranked_external_ids=ranked if ranked is not None else [works[0].external_id],
            rationale="why",
        )

    return ReviewSteps(extract_claims=extract, assess_relevance=assess, verify_claim=verify), calls


def caches(tmp_path):
    conn = connect(str(tmp_path / "t.db"))
    from app.store.work_cache import WorkCache

    return WorkCache(conn), ClaimVerificationCache(conn)


CITED = Claim(block_id="sec-1/p-1", text="Cited claim text", has_citation=True, reference_ids=["ref-1"])
UNCITED = Claim(block_id="sec-1/p-1", text="Uncited claim text", has_citation=False)


async def test_supported_cited_claim_yields_no_finding_and_caches(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    work_cache.put("W1", make_work())
    steps, calls = make_steps([CITED])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([]), s2=FakeSearchClient([]),
        work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    assert result.findings == []
    assert result.stats.supported == 1 and result.stats.cited_claims == 1
    assert calls["verify"] == 1
    assert claim_cache.get(claim_fingerprint("Cited claim text"), "W1") is not None


async def test_cached_verdict_skips_verify_call(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    work_cache.put("W1", make_work())
    claim_cache.put(claim_fingerprint("Cited claim text"), "W1", Verdict.SUPPORTED, "ev", "m")
    steps, calls = make_steps([CITED])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([]), s2=FakeSearchClient([]),
        work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    assert calls["verify"] == 0 and result.stats.supported == 1


async def test_unsupported_verdict_becomes_finding(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    work_cache.put("W1", make_work())
    steps, _ = make_steps([CITED], verdict=Verdict.UNSUPPORTED)
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([]), s2=FakeSearchClient([]),
        work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.UNSUPPORTED
    assert finding.source is not None and finding.source.external_id == "W1"


async def test_unresolved_cited_ref_is_unverifiable(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    steps, calls = make_steps([CITED])
    result = await review_paper(
        make_doc(resolved=False), steps=steps, openalex=FakeSearchClient([]),
        s2=FakeSearchClient([]), work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.UNVERIFIABLE and finding.source is None
    assert calls["verify"] == 0


async def test_missing_abstract_is_unverifiable_and_cached(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    work_cache.put("W1", make_work(abstract=None))
    steps, calls = make_steps([CITED])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([]), s2=FakeSearchClient([]),
        work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.UNVERIFIABLE
    assert calls["verify"] == 0
    assert claim_cache.get(claim_fingerprint("Cited claim text"), "W1").verdict == Verdict.UNVERIFIABLE


async def test_uncited_claim_with_relevant_result(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    candidate = make_work(external_id="W9")
    steps, calls = make_steps([UNCITED])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([candidate]),
        s2=FakeSearchClient([]), work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.UNCITED_CLAIM
    assert finding.source.external_id == "W9"
    assert calls["assess"] == 1


async def test_uncited_claim_no_results_is_honest_missing_work(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    steps, calls = make_steps([UNCITED])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([]), s2=FakeSearchClient([]),
        work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.MISSING_WORK and finding.source is None
    assert calls["assess"] == 0


async def test_uncited_claim_nothing_relevant_is_missing_work(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    steps, _ = make_steps([UNCITED], ranked=[])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([make_work("W9")]),
        s2=FakeSearchClient([]), work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.MISSING_WORK and finding.source is None


async def test_progress_reaches_total(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    work_cache.put("W1", make_work())
    steps, _ = make_steps([CITED, UNCITED])
    seen = []
    await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([make_work("W9")]),
        s2=FakeSearchClient([]), work_cache=work_cache, claim_cache=claim_cache,
        model_name="m", progress_cb=lambda d, t: seen.append((d, t)),
    )
    assert seen[0] == (0, 0)        # extraction phase, total unknown
    assert seen[-1] == (2, 2)       # all claims checked
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_review.py -v`
Expected: FAIL (module missing)

- [ ] **Step 3: Implement**

`backend/app/agent/review.py`:

```python
"""Peer-review pipeline: deterministic control flow, LLM steps injected.

extract_claims per section, then per-claim fan-out with bounded concurrency:
  cited   -> fetch_work + verify_claim (through ClaimVerificationCache)
  uncited -> search_external + assess_relevance
Honesty contract: every finding carries a real Work or an explicit null source
with an honest message; supported verdicts produce no finding (counted in
stats). No source = no fabricated finding, ever (SYSTEM_DESIGN §4).
"""

import asyncio
import logging
from typing import Callable

from app.agent.models import (
    Claim,
    Finding,
    FindingType,
    ReviewResult,
    ReviewStats,
    Verdict,
)
from app.agent.steps import ReviewSteps
from app.external.fetch import fetch_work
from app.ir.models import Block, Document, InTextCitation
from app.store.claim_cache import ClaimVerificationCache, claim_fingerprint
from app.store.work_cache import WorkCache

logger = logging.getLogger(__name__)

MAX_CONCURRENT_CLAIMS = 4
SEARCH_LIMIT = 5
QUERY_CHARS = 300  # search APIs choke on very long queries; the head of a claim carries the topic

VERDICT_FINDINGS = {
    Verdict.UNSUPPORTED: (
        FindingType.UNSUPPORTED,
        "The cited source's abstract does not support this claim.",
    ),
    Verdict.UNCERTAIN: (
        FindingType.WEAK_SUPPORT,
        "The cited source's abstract is on-topic but does not clearly settle this claim.",
    ),
    Verdict.UNVERIFIABLE: (
        FindingType.UNVERIFIABLE,
        "The cited source has no usable abstract to verify against.",
    ),
}


def _block_text(block: Block, anchors: dict[str, InTextCitation]) -> str:
    """Render a block's inline nodes with citation markers as [cites: ref-ids]."""
    parts = []
    for node in block.content:
        if node.kind == "text":
            parts.append(node.text)
        else:
            anchor = anchors.get(node.citation_id)
            ids = ", ".join(anchor.reference_ids) if anchor else "?"
            parts.append(f" [cites: {ids}]")
    return "".join(parts)


async def review_paper(
    doc: Document,
    *,
    steps: ReviewSteps,
    openalex,
    s2,
    work_cache: WorkCache,
    claim_cache: ClaimVerificationCache,
    model_name: str,
    progress_cb: Callable[[int, int], None] | None = None,
) -> ReviewResult:
    anchors = {c.id: c for c in doc.citations}
    refs_by_id = {r.id: r for r in doc.references}

    if progress_cb is not None:
        progress_cb(0, 0)  # extraction phase — claim total unknown yet

    claims: list[Claim] = []
    for section in doc.sections:
        blocks = [(b.id, _block_text(b, anchors)) for b in section.blocks if b.content]
        if blocks:
            claims.extend(await steps.extract_claims(section.heading, blocks))

    stats = ReviewStats(claims_total=len(claims))
    findings: list[Finding] = []
    done = 0
    sem = asyncio.Semaphore(MAX_CONCURRENT_CLAIMS)

    async def check(claim: Claim) -> None:
        nonlocal done
        try:
            async with sem:
                if claim.has_citation and claim.reference_ids:
                    stats.cited_claims += 1
                    findings.extend(await _check_cited(claim))
                else:
                    stats.uncited_claims += 1
                    findings.extend(await _check_uncited(claim))
        except Exception:  # noqa: BLE001 — one bad claim must not abort the review
            logger.exception("claim check failed: %.60s", claim.text)
            findings.append(
                Finding(
                    type=FindingType.UNVERIFIABLE,
                    claim_text=claim.text,
                    block_id=claim.block_id,
                    message="Verification failed unexpectedly; treat this claim as unchecked.",
                    source=None,
                )
            )
        done += 1
        if progress_cb is not None:
            progress_cb(done, len(claims))

    async def _check_cited(claim: Claim) -> list[Finding]:
        out: list[Finding] = []
        fp = claim_fingerprint(claim.text)
        for ref_id in claim.reference_ids:
            ref = refs_by_id.get(ref_id)
            if ref is None or ref.resolution.matched_id is None:
                out.append(
                    Finding(
                        type=FindingType.UNVERIFIABLE,
                        claim_text=claim.text,
                        block_id=claim.block_id,
                        message=f"Cited reference {ref_id} has no resolved external record; "
                        "the claim cannot be verified against a real source.",
                        source=None,
                    )
                )
                continue
            external_id = ref.resolution.matched_id
            cached = claim_cache.get(fp, external_id)
            if cached is not None:
                verdict, evidence = cached.verdict, cached.evidence
            else:
                work = await fetch_work(
                    external_id, ref.resolution.source, openalex, s2, work_cache
                )
                if work is None or not work.abstract:
                    verdict, evidence = Verdict.UNVERIFIABLE, "no abstract available"
                else:
                    result = await steps.verify_claim(claim.text, work)
                    verdict, evidence = result.verdict, result.evidence
                claim_cache.put(fp, external_id, verdict, evidence, model_name)
            if verdict == Verdict.SUPPORTED:
                stats.supported += 1
                continue
            finding_type, base_message = VERDICT_FINDINGS[verdict]
            out.append(
                Finding(
                    type=finding_type,
                    claim_text=claim.text,
                    block_id=claim.block_id,
                    message=f"{base_message} {evidence}".strip(),
                    source=work_cache.get(external_id),
                )
            )
        return out

    async def _check_uncited(claim: Claim) -> list[Finding]:
        query = claim.text[:QUERY_CHARS]
        works = await openalex.search(query)
        if not works:
            works = await s2.search(query)
        if not works:
            return [
                Finding(
                    type=FindingType.MISSING_WORK,
                    claim_text=claim.text,
                    block_id=claim.block_id,
                    message="No source found in OpenAlex or Semantic Scholar for this claim "
                    "— reported honestly rather than fabricated.",
                    source=None,
                )
            ]
        assessment = await steps.assess_relevance(claim.text, works)
        by_id = {w.external_id: w for w in works}
        chosen = next(
            (by_id[i] for i in assessment.ranked_external_ids if i in by_id), None
        )
        if chosen is None:
            return [
                Finding(
                    type=FindingType.MISSING_WORK,
                    claim_text=claim.text,
                    block_id=claim.block_id,
                    message=f"Search returned {len(works)} candidates but none were judged "
                    f"relevant. {assessment.rationale}".strip(),
                    source=None,
                )
            ]
        return [
            Finding(
                type=FindingType.UNCITED_CLAIM,
                claim_text=claim.text,
                block_id=claim.block_id,
                message=f"This claim has no citation; a candidate source was found "
                f"({chosen.method} search). {assessment.rationale}".strip(),
                source=chosen,
            )
        ]

    await asyncio.gather(*(check(c) for c in claims))
    return ReviewResult(findings=findings, stats=stats)
```

Note on `openalex.search(query)`/`s2.search(query)`: the clients take `per_page`/`limit` kwargs with default 10 — pass `SEARCH_LIMIT` explicitly only if the test fakes accept kwargs (they do via `**kw`). Use `await openalex.search(query, per_page=SEARCH_LIMIT)` and `await s2.search(query, limit=SEARCH_LIMIT)`.

- [ ] **Step 4: Run tests**

Run: `uv run pytest tests/test_review.py -v`
Expected: PASS. Then `uv run pytest` — all pass.

- [ ] **Step 5: Commit**

```bash
git add backend/app/agent/review.py backend/tests/test_review.py
git commit -m "feat: grounded peer-review pipeline with per-claim fan-out and caching"
```

---

### Task 10: ReviewStore + review API + app wiring

Review runs as a background job mirroring parse/resolve: POST starts it, GET polls. No API key configured → 503, honestly.

**Files:**
- Modify: `backend/app/store/db.py` (reviews table)
- Create: `backend/app/store/reviews.py`
- Create: `backend/app/api/review.py`
- Modify: `backend/app/main.py` (wire claude/claim_cache/reviews/router)
- Test: `backend/tests/test_reviews_store.py`, `backend/tests/test_review_api.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_reviews_store.py`:

```python
from app.agent.models import Finding, FindingType, ReviewResult, ReviewStats
from app.store.db import connect
from app.store.reviews import ReviewStatus, ReviewStore


def make_store(tmp_path):
    return ReviewStore(connect(str(tmp_path / "t.db")))


def test_create_and_latest(tmp_path):
    store = make_store(tmp_path)
    store.create("r1", "p1")
    rec = store.latest("p1")
    assert rec.id == "r1" and rec.status == ReviewStatus.RUNNING
    assert store.latest("nope") is None


def test_save_result_and_done(tmp_path):
    store = make_store(tmp_path)
    store.create("r1", "p1")
    result = ReviewResult(
        findings=[Finding(type=FindingType.MISSING_WORK, claim_text="c", message="m")],
        stats=ReviewStats(claims_total=1),
    )
    store.save_result("r1", result)
    store.set_status("r1", ReviewStatus.DONE)
    rec = store.latest("p1")
    assert rec.status == ReviewStatus.DONE
    assert rec.result.findings[0].claim_text == "c"


def test_latest_returns_newest(tmp_path):
    store = make_store(tmp_path)
    store.create("r1", "p1")
    store.create("r2", "p1")
    assert store.latest("p1").id == "r2"


def test_progress_and_failure(tmp_path):
    store = make_store(tmp_path)
    store.create("r1", "p1")
    store.set_progress("r1", 2, 5)
    store.set_status("r1", ReviewStatus.FAILED, error="boom")
    rec = store.latest("p1")
    assert (rec.progress_done, rec.progress_total) == (2, 5)
    assert rec.status == ReviewStatus.FAILED and rec.error == "boom"
```

`backend/tests/test_review_api.py` — build the app with fakes; seed a ready paper directly through the store (no GROBID needed). Reuse `make_doc`-style IR building from `tests/test_review.py` (import or duplicate the small helper):

```python
from fastapi.testclient import TestClient

from app.agent.models import ClaimExtraction
from app.config import Settings
from app.main import create_app
from app.store.papers import PaperStatus


class FakeClaude:
    """Returns an empty claim extraction for every call — review completes with 0 claims."""

    async def complete_json(self, *, system, user, output_model, max_tokens=2048):
        return ClaimExtraction()


class FakeSearchClient:
    async def search(self, query, **kw):
        return []

    async def fetch_by_id(self, external_id):
        return None

    async def fetch_by_doi(self, doi):
        return None


def make_client(tmp_path, claude=None):
    settings = Settings(db_path=str(tmp_path / "t.db"), anthropic_api_key="")
    app = create_app(
        settings, openalex=FakeSearchClient(), s2=FakeSearchClient(), claude=claude
    )
    return TestClient(app), app


def seed_ready_paper(app, doc):
    app.state.papers.create("p1", "f.pdf")
    app.state.papers.save_ir("p1", doc)
    app.state.papers.set_status("p1", PaperStatus.READY)


def test_post_without_api_key_is_503(tmp_path, simple_doc):
    client, app = make_client(tmp_path, claude=None)
    seed_ready_paper(app, simple_doc)
    resp = client.post("/api/papers/p1/review")
    assert resp.status_code == 503


def test_post_unknown_paper_is_404(tmp_path):
    client, _ = make_client(tmp_path, claude=FakeClaude())
    assert client.post("/api/papers/nope/review").status_code == 404


def test_post_not_ready_is_409(tmp_path):
    client, app = make_client(tmp_path, claude=FakeClaude())
    app.state.papers.create("p1", "f.pdf")  # still parsing
    assert client.post("/api/papers/p1/review").status_code == 409


def test_review_roundtrip(tmp_path, simple_doc):
    client, app = make_client(tmp_path, claude=FakeClaude())
    seed_ready_paper(app, simple_doc)
    resp = client.post("/api/papers/p1/review")
    assert resp.status_code == 202
    # TestClient runs the background task before returning
    poll = client.get("/api/papers/p1/review")
    assert poll.status_code == 200
    body = poll.json()
    assert body["status"] == "done"
    assert body["result"]["stats"]["claims_total"] == 0


def test_get_without_review_is_404(tmp_path, simple_doc):
    client, app = make_client(tmp_path, claude=FakeClaude())
    seed_ready_paper(app, simple_doc)
    assert client.get("/api/papers/p1/review").status_code == 404
```

Add a `simple_doc` fixture (in this file or `conftest.py`) building a minimal valid `Document` — one section/block/reference/citation, like `make_doc` in `tests/test_review.py`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `uv run pytest tests/test_reviews_store.py tests/test_review_api.py -v`
Expected: FAIL

- [ ] **Step 3: Implement — reviews table + store**

Add to `SCHEMA` in `backend/app/store/db.py`:

```sql
CREATE TABLE IF NOT EXISTS reviews (
    id             TEXT PRIMARY KEY,
    paper_id       TEXT NOT NULL,
    status         TEXT NOT NULL,
    error          TEXT,
    result         TEXT,
    progress_done  INTEGER,
    progress_total INTEGER,
    created_at     TEXT DEFAULT CURRENT_TIMESTAMP
);
```

`backend/app/store/reviews.py`:

```python
"""Review jobs: one row per requested review, findings stored as JSON."""

import sqlite3
from enum import StrEnum

from pydantic import BaseModel

from app.agent.models import ReviewResult


class ReviewStatus(StrEnum):
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ReviewRecord(BaseModel):
    id: str
    paper_id: str
    status: ReviewStatus
    error: str | None = None
    result: ReviewResult | None = None
    progress_done: int | None = None
    progress_total: int | None = None


class ReviewStore:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def create(self, review_id: str, paper_id: str) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO reviews (id, paper_id, status) VALUES (?, ?, ?)",
                (review_id, paper_id, ReviewStatus.RUNNING),
            )

    def set_status(self, review_id: str, status: ReviewStatus, error: str | None = None) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE reviews SET status = ?, error = ? WHERE id = ?",
                (status, error, review_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"set_status: no review with id {review_id!r}")

    def set_progress(self, review_id: str, done: int, total: int) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE reviews SET progress_done = ?, progress_total = ? WHERE id = ?",
                (done, total, review_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"set_progress: no review with id {review_id!r}")

    def save_result(self, review_id: str, result: ReviewResult) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE reviews SET result = ? WHERE id = ?",
                (result.model_dump_json(), review_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"save_result: no review with id {review_id!r}")

    def latest(self, paper_id: str) -> ReviewRecord | None:
        row = self._conn.execute(
            "SELECT id, paper_id, status, error, result, progress_done, progress_total "
            "FROM reviews WHERE paper_id = ? ORDER BY rowid DESC LIMIT 1",
            (paper_id,),
        ).fetchone()
        if row is None:
            return None
        return ReviewRecord(
            id=row[0],
            paper_id=row[1],
            status=row[2],
            error=row[3],
            result=ReviewResult.model_validate_json(row[4]) if row[4] else None,
            progress_done=row[5],
            progress_total=row[6],
        )
```

- [ ] **Step 4: Implement — API router**

`backend/app/api/review.py`:

```python
"""Review API: request a review (async job) and poll its findings."""

import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel

from app.agent.models import ReviewResult
from app.agent.review import review_paper
from app.agent.steps import claude_steps
from app.store.papers import PaperStatus
from app.store.reviews import ReviewStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/papers/{paper_id}/review", tags=["review"])


class ReviewResponse(BaseModel):
    id: str
    status: ReviewStatus
    error: str | None = None
    result: ReviewResult | None = None
    progress_done: int | None = None
    progress_total: int | None = None


@router.post("", response_model=ReviewResponse, status_code=202)
async def request_review(
    paper_id: str, background: BackgroundTasks, request: Request
) -> ReviewResponse:
    state = request.app.state
    record = state.papers.get(paper_id)
    if record is None:
        raise HTTPException(status_code=404, detail="unknown paper id")
    if record.status != PaperStatus.READY:
        raise HTTPException(status_code=409, detail=f"paper is {record.status}, not ready")
    if state.claude is None:
        raise HTTPException(
            status_code=503,
            detail="ANTHROPIC_API_KEY is not configured; review is unavailable",
        )
    review_id = uuid.uuid4().hex
    state.reviews.create(review_id, paper_id)
    background.add_task(run_review, review_id, paper_id, state)
    return ReviewResponse(id=review_id, status=ReviewStatus.RUNNING)


@router.get("", response_model=ReviewResponse)
async def get_review(paper_id: str, request: Request) -> ReviewResponse:
    record = request.app.state.reviews.latest(paper_id)
    if record is None:
        raise HTTPException(status_code=404, detail="no review for this paper")
    return ReviewResponse(
        id=record.id,
        status=record.status,
        error=record.error,
        result=record.result,
        progress_done=record.progress_done,
        progress_total=record.progress_total,
    )


async def run_review(review_id: str, paper_id: str, state) -> None:
    reviews = state.reviews
    try:
        doc = state.papers.load_ir(paper_id)
        if doc is None:
            raise RuntimeError("paper has no stored IR")
        logger.info("review started paper=%s review=%s", paper_id, review_id)
        result = await review_paper(
            doc,
            steps=claude_steps(state.claude),
            openalex=state.openalex,
            s2=state.s2,
            work_cache=state.work_cache,
            claim_cache=state.claim_cache,
            model_name=state.settings.anthropic_model,
            progress_cb=lambda done, total: reviews.set_progress(review_id, done, total),
        )
        reviews.save_result(review_id, result)
        reviews.set_status(review_id, ReviewStatus.DONE)
        logger.info(
            "review done paper=%s findings=%d claims=%d",
            paper_id, len(result.findings), result.stats.claims_total,
        )
    except Exception as exc:  # noqa: BLE001 — surfaced honestly, never stuck "running"
        logger.exception("review failed paper=%s", paper_id)
        reviews.set_status(review_id, ReviewStatus.FAILED, error=f"review failed: {exc}")
```

- [ ] **Step 5: Implement — main.py wiring**

```python
from app.agent.claude import ClaudeClient
from app.api.review import router as review_router
from app.store.claim_cache import ClaimVerificationCache
from app.store.reviews import ReviewStore
```

In `create_app` (signature gains `claude=None`):

```python
def create_app(
    settings: Settings | None = None, *, openalex=None, s2=None, claude=None
) -> FastAPI:
```

After the existing `app.state` lines:

```python
    app.state.claim_cache = ClaimVerificationCache(conn)
    app.state.reviews = ReviewStore(conn)
    if claude is not None:
        app.state.claude = claude
    elif settings.anthropic_api_key:
        app.state.claude = ClaudeClient(settings.anthropic_api_key, settings.anthropic_model)
    else:
        app.state.claude = None  # review endpoint 503s honestly
```

And register the router:

```python
    app.include_router(review_router)
```

- [ ] **Step 6: Run tests**

Run: `uv run pytest`
Expected: all pass.

- [ ] **Step 7: Commit**

```bash
git add backend/app/store/ backend/app/api/review.py backend/app/main.py backend/tests/
git commit -m "feat: review job store, API endpoints, and app wiring"
```

---

### Task 11: Frontend review UI

Types, client functions, and a ReviewPanel: button → progress → grouped findings, every finding linked to its real source URL with the honest `method` tag.

**Files:**
- Modify: `frontend/src/api/types.ts`
- Modify: `frontend/src/api/client.ts`
- Create: `frontend/src/views/ReviewPanel.tsx`
- Modify: `frontend/src/views/ParseView.tsx` (mount the panel)

- [ ] **Step 1: Types**

Append to `frontend/src/api/types.ts`:

```ts
export type ReviewStatus = 'running' | 'done' | 'failed'

export type FindingType =
  | 'missing_work'
  | 'uncited_claim'
  | 'weak_support'
  | 'unsupported'
  | 'unverifiable'

export interface WorkVM {
  external_id: string
  source: 'openalex' | 'semantic_scholar'
  title: string
  authors: string[]
  year?: number | null
  url?: string | null
  abstract?: string | null
  method: 'keyword' | 'relevance' | 'embedding'
}

export interface FindingVM {
  type: FindingType
  claim_text: string
  block_id?: string | null
  message: string
  source?: WorkVM | null
  confidence?: number | null
}

export interface ReviewStatsVM {
  claims_total: number
  cited_claims: number
  uncited_claims: number
  supported: number
}

export interface ReviewResultVM {
  findings: FindingVM[]
  stats: ReviewStatsVM
}

export interface ReviewResponse {
  id: string
  status: ReviewStatus
  error?: string | null
  result?: ReviewResultVM | null
  progress_done?: number | null
  progress_total?: number | null
}
```

- [ ] **Step 2: Client**

Append to `frontend/src/api/client.ts`:

```ts
import type { ReviewResponse } from './types'   // merge into the existing import line

export async function requestReview(paperId: string): Promise<ReviewResponse> {
  const resp = await fetch(`/api/papers/${paperId}/review`, { method: 'POST' })
  if (!resp.ok) {
    const detail = await resp.json().then((b) => b.detail).catch(() => resp.status)
    throw new Error(`review request failed: ${detail}`)
  }
  return resp.json()
}

export async function getReview(paperId: string): Promise<ReviewResponse> {
  const resp = await fetch(`/api/papers/${paperId}/review`)
  if (!resp.ok) throw new Error(`review fetch failed: ${resp.status}`)
  return resp.json()
}
```

- [ ] **Step 3: ReviewPanel**

`frontend/src/views/ReviewPanel.tsx`:

```tsx
import { useEffect, useRef, useState } from 'react'
import { getReview, requestReview } from '../api/client'
import type { FindingType, FindingVM, ReviewResponse } from '../api/types'

const POLL_MS = 2000

const TYPE_LABELS: Record<FindingType, string> = {
  unsupported: 'Unsupported claims',
  weak_support: 'Weakly supported claims',
  unverifiable: 'Unverifiable claims',
  uncited_claim: 'Uncited claims with candidate sources',
  missing_work: 'Uncited claims — no source found',
}

const TYPE_ORDER: FindingType[] = [
  'unsupported',
  'weak_support',
  'unverifiable',
  'uncited_claim',
  'missing_work',
]

export function ReviewPanel({ paperId }: { paperId: string }) {
  const [review, setReview] = useState<ReviewResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const timerRef = useRef<number>()

  // poll while running
  useEffect(() => {
    if (review?.status !== 'running') return
    let cancelled = false
    const tick = async () => {
      try {
        const resp = await getReview(paperId)
        if (cancelled) return
        setReview(resp)
        if (resp.status === 'running') timerRef.current = window.setTimeout(tick, POLL_MS)
      } catch (err) {
        if (!cancelled) setError(String(err))
      }
    }
    timerRef.current = window.setTimeout(tick, POLL_MS)
    return () => {
      cancelled = true
      window.clearTimeout(timerRef.current)
    }
  }, [paperId, review?.status])

  const start = async () => {
    setError(null)
    setBusy(true)
    try {
      setReview(await requestReview(paperId))
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  if (!review || review.status === 'failed') {
    return (
      <section className="review-panel">
        <h2>Peer review</h2>
        <p className="hint">
          Extracts claims and checks them against real OpenAlex / Semantic Scholar records.
        </p>
        {review?.status === 'failed' && <p className="error">Review failed: {review.error}</p>}
        {error && <p className="error">{error}</p>}
        <button onClick={start} disabled={busy}>
          {busy ? 'Starting…' : review ? 'Retry review' : 'Run peer review'}
        </button>
      </section>
    )
  }

  if (review.status === 'running') {
    const total = review.progress_total ?? 0
    return (
      <section className="review-panel">
        <h2>Peer review</h2>
        {total > 0 ? (
          <>
            <p>
              Checking claims… <strong>{review.progress_done ?? 0}/{total}</strong>
            </p>
            <progress value={review.progress_done ?? 0} max={total} />
          </>
        ) : (
          <p>Extracting claims…</p>
        )}
        {error && <p className="error">{error}</p>}
      </section>
    )
  }

  const result = review.result
  if (!result) return null
  const grouped = TYPE_ORDER.map(
    (t) => [t, result.findings.filter((f) => f.type === t)] as const,
  ).filter(([, fs]) => fs.length > 0)

  return (
    <section className="review-panel">
      <h2>Peer review</h2>
      <p className="review-stats">
        {result.stats.claims_total} claims checked · {result.stats.supported} supported ·{' '}
        {result.findings.length} findings
      </p>
      {grouped.length === 0 && (
        <p>No issues found — every checked claim was supported by its cited source.</p>
      )}
      {grouped.map(([type, findings]) => (
        <details key={type} open>
          <summary>
            {TYPE_LABELS[type]} ({findings.length})
          </summary>
          <ul className="findings">
            {findings.map((f, i) => (
              <FindingItem key={i} finding={f} />
            ))}
          </ul>
        </details>
      ))}
      <button onClick={start} disabled={busy}>
        Re-run review
      </button>
    </section>
  )
}

function FindingItem({ finding }: { finding: FindingVM }) {
  return (
    <li className={`finding finding-${finding.type}`}>
      <blockquote>“{finding.claim_text}”</blockquote>
      <p>{finding.message}</p>
      <p className="finding-meta">
        {finding.source ? (
          <>
            <a href={finding.source.url ?? '#'} target="_blank" rel="noreferrer">
              {finding.source.title}
              {finding.source.year ? ` (${finding.source.year})` : ''}
            </a>{' '}
            <span className="badge muted">
              {finding.source.source === 'openalex' ? 'OpenAlex' : 'Semantic Scholar'}
            </span>{' '}
            <span className="badge muted">{finding.source.method} search</span>
          </>
        ) : (
          <span className="badge warn">no source found</span>
        )}
        {finding.block_id && (
          <>
            {' '}
            <a className="warning-link" href={`#${finding.block_id}`}>
              go to paragraph
            </a>
          </>
        )}
      </p>
    </li>
  )
}
```

- [ ] **Step 4: Mount in ParseView**

In `frontend/src/views/ParseView.tsx`, the panel needs the paper id — add `paperId: string` to `Props`, pass it from `App.tsx` (`paperId={paperId}`), and render `<ReviewPanel paperId={paperId} />` directly below `<ReportPanel paper={paper} />`:

```tsx
import { ReviewPanel } from './ReviewPanel'
```

```tsx
      <ReportPanel paper={paper} />
      <ReviewPanel paperId={paperId} />
```

- [ ] **Step 5: Verify**

Run: `npm run build` (from `frontend/`)
Expected: clean build.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/api/ frontend/src/views/ReviewPanel.tsx frontend/src/views/ParseView.tsx frontend/src/App.tsx
git commit -m "feat: review panel — run review, poll progress, grounded findings"
```

---

### Task 12: UI redesign — modern agent workspace

Time-boxed restyle (the brief grades design > code > UX; don't gold-plate). Target: a clean two-pane "agent workspace" — paper content left, agent rail right (parse report + review), app bar on top. If the `frontend-design` skill is available to you, you may use it for taste; the structure and tokens below are the spec either way.

**Files:**
- Modify: `frontend/src/index.css` (full rewrite)
- Modify: `frontend/src/App.tsx` (app shell)
- Modify: `frontend/src/views/ParseView.tsx` (two-pane layout)
- Modify: `frontend/src/views/UploadView.tsx` (hero card)

- [ ] **Step 1: Layout restructure**

`ParseView` becomes a grid: `<div className="workspace">` containing `<article className="paper-pane">` (title/authors/abstract/sections/references/bibliography) and `<aside className="agent-rail">` (ReportPanel + ReviewPanel, sticky). The toolbar (style picker + "Upload another") moves to an app bar rendered by `App.tsx`:

```tsx
// App.tsx — wrap all post-upload states with the shell
<div className="app-shell">
  <header className="app-bar">
    <span className="brand">Paper Improvement Agent</span>
    {response?.status === 'ready' && (
      <div className="app-bar-actions">
        <label className="style-select">
          Style{' '}
          <select value={style} onChange={(e) => setStyle(e.target.value)}>
            {['ieee', 'apa', 'vancouver'].map((s) => (
              <option key={s} value={s}>{s.toUpperCase()}</option>
            ))}
          </select>
        </label>
        <button className="secondary" onClick={() => setPaperId(null)}>New paper</button>
      </div>
    )}
  </header>
  <main>…existing state branches…</main>
</div>
```

Remove the style picker/reset button from `ParseView`'s header (the `style`, `onStyleChange`, `onReset` props move up or drop; keep `paper`, `paperId`). The upload screen keeps the shell but with an empty app-bar action area.

- [ ] **Step 2: index.css rewrite**

Replace `frontend/src/index.css` with a small design system. Tokens and key rules (complete file — adjust selectors to match the JSX you actually produce, and keep the existing functional classes `.badge`, `.error`, `.warning-link`, `.bibliography`, `.findings` working):

```css
:root {
  --bg: #f6f6f8;
  --surface: #ffffff;
  --border: #e4e4e9;
  --text: #1a1a1f;
  --muted: #6e6e7a;
  --accent: #4f46e5;
  --accent-soft: #eef2ff;
  --ok: #16a34a;
  --warn: #d97706;
  --bad: #dc2626;
  --radius: 10px;
  --shadow: 0 1px 3px rgb(0 0 0 / 0.07);
}

* { box-sizing: border-box; }

body {
  margin: 0;
  font-family: 'Inter', -apple-system, 'Segoe UI', Roboto, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.55;
}

.app-shell { min-height: 100vh; display: flex; flex-direction: column; }

.app-bar {
  display: flex; align-items: center; justify-content: space-between;
  padding: 0.65rem 1.25rem;
  background: var(--surface);
  border-bottom: 1px solid var(--border);
  position: sticky; top: 0; z-index: 10;
}
.brand { font-weight: 650; letter-spacing: -0.01em; }
.app-bar-actions { display: flex; gap: 0.75rem; align-items: center; }

main { flex: 1; padding: 1.25rem; max-width: 1280px; width: 100%; margin: 0 auto; }

.workspace {
  display: grid;
  grid-template-columns: minmax(0, 1fr) 380px;
  gap: 1.25rem;
  align-items: start;
}
.agent-rail { position: sticky; top: 4rem; display: flex; flex-direction: column; gap: 1rem; }
@media (max-width: 900px) { .workspace { grid-template-columns: 1fr; } .agent-rail { position: static; } }

.paper-pane, .report, .review-panel, .upload-card, .status-card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: var(--radius);
  box-shadow: var(--shadow);
  padding: 1.25rem 1.5rem;
}

h1 { font-size: 1.45rem; letter-spacing: -0.02em; margin: 0 0 0.25rem; }
h2 { font-size: 1.05rem; margin: 1.5rem 0 0.5rem; }
.report h2, .review-panel h2 { margin-top: 0; }
.authors { color: var(--muted); margin-top: 0; }
.hint { color: var(--muted); font-size: 0.9rem; }

button {
  font: inherit;
  background: var(--accent);
  color: #fff;
  border: none;
  border-radius: 8px;
  padding: 0.5rem 1rem;
  cursor: pointer;
}
button:hover { filter: brightness(1.08); }
button:disabled { opacity: 0.5; cursor: default; }
button.secondary {
  background: var(--surface);
  color: var(--text);
  border: 1px solid var(--border);
}

select {
  font: inherit;
  padding: 0.3rem 0.5rem;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--surface);
}

progress {
  width: 100%;
  height: 8px;
  appearance: none;
  border: none;
  border-radius: 99px;
  overflow: hidden;
  background: var(--accent-soft);
}
progress::-webkit-progress-bar { background: var(--accent-soft); }
progress::-webkit-progress-value { background: var(--accent); }
progress::-moz-progress-bar { background: var(--accent); }

.badge {
  display: inline-block;
  font-size: 0.72rem;
  font-weight: 600;
  padding: 0.1rem 0.5rem;
  border-radius: 99px;
  vertical-align: middle;
}
.badge.ok { background: #f0fdf4; color: var(--ok); }
.badge.warn { background: #fffbeb; color: var(--warn); }
.badge.bad { background: #fef2f2; color: var(--bad); }
.badge.muted { background: var(--bg); color: var(--muted); }

.citation { color: var(--accent); text-decoration: none; }
.citation:hover { text-decoration: underline; }
.warning-link { color: var(--accent); }

.references, .findings { list-style: none; padding-left: 0; }
.references li, .findings li {
  padding: 0.5rem 0;
  border-bottom: 1px solid var(--border);
}
.references li:last-child, .findings li:last-child { border-bottom: none; }

.bibliography { list-style: none; padding-left: 0; }
.bibliography li { padding: 0.25rem 0; }

.finding blockquote {
  margin: 0 0 0.3rem;
  padding-left: 0.75rem;
  border-left: 3px solid var(--accent);
  color: var(--muted);
  font-style: italic;
}
.finding-meta { font-size: 0.85rem; }
.review-stats { color: var(--muted); font-size: 0.9rem; }

details summary { cursor: pointer; font-weight: 600; margin: 0.5rem 0; }

.error { color: var(--bad); }

.upload-card { max-width: 480px; margin: 14vh auto 0; text-align: center; }
.upload-card input[type='file'] { margin: 1rem 0; width: 100%; }

.status-card { max-width: 480px; margin: 14vh auto 0; text-align: center; }
```

Wrap the processing/failed states in `App.tsx` with `<div className="status-card">…</div>` and `UploadView`'s root with `className="upload-card"`.

- [ ] **Step 3: Verify**

Run: `npm run build`
Expected: clean build. Then a quick manual sanity pass with the dev server if the backend is up (`npm run dev`, upload a small PDF): app bar present, two-pane layout, sticky agent rail, progress bars styled, findings cards readable. This step is visual judgment — fix anything that looks broken before committing.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/
git commit -m "feat: agent-workspace UI — app bar, two-pane layout, design tokens"
```

---

### Task 13: README + live verification

**Files:**
- Modify: `README.md`

- [ ] **Step 1: README updates**

- Status line: parse → resolve → review working (Plans 1–3); NL editing + export (Plan 4) in progress.
- Quickstart: note that review requires `ANTHROPIC_API_KEY` in `.env.local`; mention optional `ANTHROPIC_MODEL` override.
- Known limitations: add "Review verdicts are abstract-only — sources without abstracts surface as `unverifiable` rather than being guessed at" and "Search uses keyword/relevance APIs (tagged per finding); no embedding search."

- [ ] **Step 2: Full-suite + build verification**

Run: `uv run pytest` (backend) and `npm run build` (frontend)
Expected: all green.

- [ ] **Step 3: Live end-to-end check (requires GROBID + real keys in .env.local)**

Start the backend, upload a real PDF through the UI, run a review, and confirm: progress bar during resolve, review progress during claim checks, findings each linking to a real source URL. If GROBID/keys are unavailable, state that honestly in the task report instead of claiming verification.

- [ ] **Step 4: Commit**

```bash
git add README.md
git commit -m "docs: README — review stage, key requirements, limitations"
```

---

## Self-review notes

- Spec coverage: 5.1 (steps; `classify_intent`/drafting explicitly deferred to Plan 4 where the router needs them) ✓ 5.2 (pipeline w/ injection + ClaimVerificationCache) ✓ 5.3 (async job + polling) ✓ 5.4 (UI with real source URL + method tag) ✓ chores: style 400 ✓ logging ✓ parallel resolve + progress ✓ redesign ✓.
- Type consistency: `ReviewSteps` (Task 6) is what Task 9 injects and Task 10 builds via `claude_steps`; `Finding.source: Work | None` matches the `WorkVM` TS mirror; `ReviewStatus` strings match the TS union.
- Known trade-offs (carry to tech-debt register, do not fix now): findings list ordering is nondeterministic under concurrency (grouped in UI, so invisible); claim extraction is sequential per section (bounded by section count, fine); `confidence` on Finding is unused until a scorer exists.

---

## Outcome (2026-06-11)

All 13 tasks landed on `main` (750a970 … 54f3b7a). Backend suite: **128 passed**; frontend builds clean.

**Live e2e (attention.pdf, GROBID + real keys):**
- Upload → ready in 34s cold; **9s on re-upload** (WorkCache + ResolutionCache hits — the cache architecture working as designed).
- Resolve progress visible while resolving (`39/40` ticks in the API + UI bar).
- Peer review: **115 claims** extracted across 24 sections, completed in 278s with live per-claim progress (0→115). Result: 134 findings (44 missing_work, 34 uncited_claim, 30 unverifiable, 21 weak_support, 5 unsupported), 1 supported. Every sourced finding carries a real URL + honest `method` tag; sourceless findings say so explicitly.
- Dev gotcha hit during verification: a stale uvicorn (old code) was still bound to :8000 — symptoms were "missing progress fields." Restart the backend after pulling new code.

## Tech-debt register (carry into Plan 4 or later)

1. **Claim extraction is sequential per section** — ~127s of "Extracting claims…" with (0,0) progress on a 24-section paper before per-claim progress starts. Parallelize extraction with bounded gather and/or count sections as progress units.
2. **Uncited-claim path has no cache** — re-running review re-pays search + assess_relevance for every uncited claim; only cited-claim verdicts cache (ClaimVerificationCache). A (claim_fingerprint → assessment) cache would make re-reviews fast.
3. **`stats.supported` counts per (claim, ref) verification**, not per claim — a 2-ref claim can add 2. Misleading only if surfaced as "claims supported".
4. **Findings order is nondeterministic** under the concurrent fan-out (UI groups by type, so invisible today).
5. **Cached-verdict findings may carry `source: null`** if the Work vanished from WorkCache across runs while the verdict survived — message wording then implies an abstract was read. Only possible with mismatched/deleted dev DBs.
6. **Finding volume is high** (134 on attention.pdf; verify verdicts are strict). Consider severity sorting/caps or a "top issues" view.
7. Review POST allows concurrent re-POST (second row wins `latest`) — by design, but no UI guard against double-click beyond `busy`.

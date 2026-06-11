# Plan 2 — Resolve Stage, Store, API & First UI

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Match every parsed reference to a real OpenAlex/Semantic Scholar record (Resolve stage), persist papers + caches in SQLite, expose upload→parse→resolve through a FastAPI API with background processing, and ship the first UI: upload screen + parse view with the ParseReport front and center.

**Architecture:** Implements Phases 3–4 of `docs/superpowers/specs/2026-06-10-implementation-design.md`. External clients (OpenAlex primary, S2 secondary) sit behind a throttled, retrying HTTP helper and normalize everything to a `Work` model carrying an honest `method` tag. Resolve fills `Reference.resolution` (DOI-exact first, then title/author/year scoring) and caches works in SQLite's `WorkCache`. The whole IR persists as one JSON blob per paper. The API runs parse→eager-resolve as a background task with status polling. The view model is assembled per request (body walk + citeproc labels) — never stored.

**Tech Stack:** Python 3.12/uv, FastAPI + BackgroundTasks, sqlite3 (stdlib), httpx + respx, pydantic v2, citeproc-py (existing `references` module); Vite + React + TS (fetch + polling, no extra libs).

**Plan-1 carry-overs folded in:** uncited refs stay visible in the parse view's reference list (decided: export includes all; in-app bibliography stays cited-only); resolution does NOT mutate `ref.csl` — canonical metadata lives in WorkCache rows referenced by `Resolution.matched_id`; ParseReport warning text is shown verbatim in a dedicated panel.

**Existing contracts to build on (do not re-design):** `parse_pdf(pdf_bytes, filename, settings) -> Document` (app/parser/pipeline.py), `render_document(doc, style) -> RenderedView{labels, bibliography}` (app/references/render.py, raises `InconsistentDocumentError`), IR models in app/ir/models.py (`Resolution{status, source, matched_id, url, match_confidence}`), `Settings` in app/config.py, test factories in tests/helpers.py (`make_document`, `make_reference`).

---

### Task 0: StrEnum refactor of status-like model fields

Per Warren's request (2026-06-10): plain `Literal["..."]` strings become `enum.StrEnum`
classes so code gets typo-safe, autocompletable constants — while the wire/DB format stays
plain strings (`StrEnum` serializes to its value, and `member == "string"` stays true, so
every existing call site keeps working unchanged).

**Scope rule:** the inline-node discriminator fields (`TextRun.kind`, `CitationNode.kind`)
STAY `Literal` — pydantic discriminated unions require Literal tags. Everything status-like
converts.

**Files:**
- Modify: `backend/app/ir/models.py`
- Test: `backend/tests/test_ir_models.py` (append one test)

- [ ] **Step 1: Write the failing test** — append to `backend/tests/test_ir_models.py`:

```python
def test_status_fields_are_enums_that_serialize_as_strings():
    from app.ir.models import ParseStatus, ResolutionStatus

    doc = make_document()
    assert doc.references[0].parse_status is ParseStatus.PARSED
    assert doc.references[0].resolution.status is ResolutionStatus.PENDING
    dumped = doc.model_dump(mode="json")
    assert dumped["references"][0]["parse_status"] == "parsed"
    assert dumped["references"][0]["resolution"]["status"] == "pending"
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd backend && uv run pytest tests/test_ir_models.py -v`
Expected: FAIL — `ImportError: cannot import name 'ParseStatus'`

- [ ] **Step 3: Implement in `backend/app/ir/models.py`**

Add `from enum import StrEnum` to the imports, then add after the imports:

```python
class ParseStatus(StrEnum):
    PARSED = "parsed"
    UNPARSEABLE = "unparseable"


class ResolutionStatus(StrEnum):
    PENDING = "pending"
    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"


class ExternalSource(StrEnum):
    OPENALEX = "openalex"
    SEMANTIC_SCHOLAR = "semantic_scholar"


class BlockKind(StrEnum):
    PARAGRAPH = "paragraph"
    CAPTION = "caption"
    LIST_ITEM = "list_item"
```

Change exactly these field declarations (leave everything else untouched):

```python
class Block(BaseModel):
    ...
    kind: BlockKind = BlockKind.PARAGRAPH

class Resolution(BaseModel):
    status: ResolutionStatus = ResolutionStatus.PENDING
    source: ExternalSource | None = None
    ...

class Reference(BaseModel):
    ...
    parse_status: ParseStatus = ParseStatus.PARSED
```

On `TextRun.kind` and `CitationNode.kind` add the comment
`# Literal, not enum: pydantic discriminated-union tag` — do NOT convert them.

- [ ] **Step 4: Run the FULL suite to verify nothing breaks**

Run: `cd backend && uv run pytest -v`
Expected: `41 passed` (40 existing — all unchanged — plus the new test). String
construction/comparison sites in tei_mapper/render/pipeline keep working because StrEnum
members equal their string values and pydantic coerces strings on validation.
Then `uv run ruff check .` clean.

- [ ] **Step 5: Commit**

```bash
git add backend/app/ir/models.py backend/tests/test_ir_models.py
git commit -m "refactor: StrEnum for status-like IR fields (wire format unchanged)"
```

---

### Task 1: Throttled, retrying HTTP helper

**Files:**
- Create: `backend/app/external/__init__.py` (empty)
- Create: `backend/app/external/http.py`
- Test: `backend/tests/test_external_http.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_external_http.py`:

```python
import httpx
import pytest
import respx
from httpx import Response

from app.external.http import RateLimiter, RetryBudgetExceeded, get_json


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


async def test_rate_limiter_spaces_calls():
    clock = FakeClock()
    limiter = RateLimiter(rate_per_sec=1.0, clock=clock, sleep=clock.sleep)
    await limiter.acquire()  # first call: no wait
    await limiter.acquire()  # second call: must wait ~1s
    await limiter.acquire()
    assert clock.sleeps == [pytest.approx(1.0), pytest.approx(1.0)]


@respx.mock
async def test_get_json_retries_on_429_then_succeeds():
    route = respx.get("http://api.test/works").mock(
        side_effect=[Response(429), Response(200, json={"ok": True})]
    )
    clock = FakeClock()
    limiter = RateLimiter(rate_per_sec=100.0, clock=clock, sleep=clock.sleep)
    async with httpx.AsyncClient() as client:
        data = await get_json(
            client, "http://api.test/works", limiter=limiter, sleep=clock.sleep
        )
    assert data == {"ok": True}
    assert route.call_count == 2
    assert any(s >= 0.5 for s in clock.sleeps)  # backoff happened


@respx.mock
async def test_get_json_gives_up_after_retries():
    respx.get("http://api.test/works").mock(return_value=Response(429))
    clock = FakeClock()
    limiter = RateLimiter(rate_per_sec=100.0, clock=clock, sleep=clock.sleep)
    async with httpx.AsyncClient() as client:
        with pytest.raises(RetryBudgetExceeded):
            await get_json(
                client, "http://api.test/works", limiter=limiter, sleep=clock.sleep
            )


@respx.mock
async def test_get_json_raises_for_http_error_status():
    respx.get("http://api.test/works").mock(return_value=Response(404))
    clock = FakeClock()
    limiter = RateLimiter(rate_per_sec=100.0, clock=clock, sleep=clock.sleep)
    async with httpx.AsyncClient() as client:
        with pytest.raises(httpx.HTTPStatusError):
            await get_json(
                client, "http://api.test/works", limiter=limiter, sleep=clock.sleep
            )
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_external_http.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.external'`

- [ ] **Step 3: Write the implementation**

`backend/app/external/__init__.py`: empty file.

`backend/app/external/http.py`:

```python
"""Shared HTTP plumbing for external academic APIs.

Client-side throttling (token bucket, capacity 1) + bounded retry with
exponential backoff on 429/5xx (DESIGN_DECISIONS §5). Injectable clock/sleep
keep the tests instant and deterministic.
"""

import asyncio
import time

import httpx


class RetryBudgetExceeded(Exception):
    """The API kept rate-limiting/erroring after all retries."""


class RateLimiter:
    """Spaces calls at least 1/rate_per_sec apart (token bucket, capacity 1)."""

    def __init__(self, rate_per_sec: float, clock=time.monotonic, sleep=asyncio.sleep):
        self._interval = 1.0 / rate_per_sec
        self._clock = clock
        self._sleep = sleep
        self._next_at: float | None = None
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = self._clock()
            if self._next_at is not None and now < self._next_at:
                await self._sleep(self._next_at - now)
                now = self._next_at
            self._next_at = now + self._interval


RETRIABLE_STATUSES = {429, 500, 502, 503, 504}


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    limiter: RateLimiter,
    params: dict | None = None,
    headers: dict | None = None,
    retries: int = 3,
    sleep=asyncio.sleep,
) -> dict:
    """GET a JSON document, throttled, with bounded backoff on 429/5xx."""
    for attempt in range(retries + 1):
        await limiter.acquire()
        resp = await client.get(url, params=params, headers=headers)
        if resp.status_code in RETRIABLE_STATUSES:
            if attempt == retries:
                break
            await sleep(0.5 * (2**attempt))
            continue
        resp.raise_for_status()
        return resp.json()
    raise RetryBudgetExceeded(f"{url} still failing after {retries} retries")
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_external_http.py -v`
Expected: `4 passed`. Then `uv run ruff check .` (clean).

- [ ] **Step 5: Commit**

```bash
git add backend/app/external/ backend/tests/test_external_http.py
git commit -m "feat: throttled retrying HTTP helper for external APIs"
```

---

### Task 2: Work model + OpenAlex client (with abstract reconstruction)

**Files:**
- Create: `backend/app/external/models.py`
- Create: `backend/app/external/openalex.py`
- Test: `backend/tests/test_openalex.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_openalex.py`:

```python
import httpx
import respx
from httpx import Response

from app.external.http import RateLimiter
from app.external.openalex import OpenAlexClient, reconstruct_abstract

OPENALEX_WORK = {
    "id": "https://openalex.org/W2741809807",
    "doi": "https://doi.org/10.1234/example",
    "title": "Prior Work",
    "publication_year": 2019,
    "authorships": [
        {"author": {"display_name": "Grace Hopper"}},
        {"author": {"display_name": "Ada Lovelace"}},
    ],
    "primary_location": {"source": {"display_name": "Journal of Things"}},
    "abstract_inverted_index": {"We": [0], "study": [1], "things.": [2]},
}


def _client() -> OpenAlexClient:
    limiter = RateLimiter(rate_per_sec=1000.0)
    return OpenAlexClient(api_key="test-key", limiter=limiter)


def test_reconstruct_abstract_orders_words_by_position():
    inverted = {"things.": [2], "We": [0], "study": [1]}
    assert reconstruct_abstract(inverted) == "We study things."


def test_reconstruct_abstract_handles_missing():
    assert reconstruct_abstract(None) is None
    assert reconstruct_abstract({}) is None


@respx.mock
async def test_search_normalizes_to_work_with_method_tag():
    route = respx.get("https://api.openalex.org/works").mock(
        return_value=Response(200, json={"results": [OPENALEX_WORK]})
    )
    [work] = await _client().search("prior work")
    assert work.external_id == "https://openalex.org/W2741809807"
    assert work.source == "openalex"
    assert work.title == "Prior Work"
    assert work.authors == ["Grace Hopper", "Ada Lovelace"]
    assert work.year == 2019
    assert work.url == "https://doi.org/10.1234/example"
    assert work.abstract == "We study things."
    assert work.method == "keyword"  # honesty: OpenAlex search is keyword/relevance ranking
    assert work.csl["title"] == "Prior Work"
    assert work.csl["author"] == [{"literal": "Grace Hopper"}, {"literal": "Ada Lovelace"}]
    assert work.csl["issued"] == {"date-parts": [[2019]]}
    assert work.csl["container-title"] == "Journal of Things"
    sent = route.calls.last.request
    assert b"api_key=test-key" in sent.url.query


@respx.mock
async def test_fetch_by_doi_returns_work():
    respx.get("https://api.openalex.org/works/doi:10.1234/example").mock(
        return_value=Response(200, json=OPENALEX_WORK)
    )
    work = await _client().fetch_by_doi("10.1234/example")
    assert work is not None
    assert work.external_id == "https://openalex.org/W2741809807"


@respx.mock
async def test_fetch_by_doi_returns_none_on_404():
    respx.get("https://api.openalex.org/works/doi:10.9999/missing").mock(
        return_value=Response(404)
    )
    assert await _client().fetch_by_doi("10.9999/missing") is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_openalex.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.external.openalex'`

- [ ] **Step 3: Write the implementation**

`backend/app/external/models.py`:

```python
"""Normalized external-work model (SYSTEM_DESIGN §4.2).

Every search/fetch result becomes a Work; `method` is the honest label of how
the result was found (keyword | relevance | embedding) — never overstated.
"""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.ir.models import ExternalSource


class SearchMethod(StrEnum):
    KEYWORD = "keyword"
    RELEVANCE = "relevance"
    EMBEDDING = "embedding"


class Work(BaseModel):
    external_id: str
    source: ExternalSource
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    url: str | None = None
    csl: dict[str, Any] = Field(default_factory=dict)
    abstract: str | None = None
    method: SearchMethod
```

`backend/app/external/openalex.py`:

```python
"""OpenAlex client (primary). Free API key required since Feb 2026.

Honesty: results carry method="keyword" — OpenAlex default search is
relevance-ranked keyword search, not semantic (DESIGN_DECISIONS §5.2).
Abstracts arrive as an inverted index and are reconstructed to plaintext.
"""

import httpx

from app.external.http import RateLimiter, get_json
from app.external.models import SearchMethod, Work
from app.ir.models import ExternalSource

BASE_URL = "https://api.openalex.org"


def reconstruct_abstract(inverted: dict[str, list[int]] | None) -> str | None:
    if not inverted:
        return None
    positions = sorted((p, word) for word, ps in inverted.items() for p in ps)
    return " ".join(word for _, word in positions) or None


def _to_work(item: dict) -> Work:
    authors = [
        a["author"]["display_name"]
        for a in item.get("authorships", [])
        if a.get("author", {}).get("display_name")
    ]
    year = item.get("publication_year")
    csl: dict = {"type": "article-journal"}
    if item.get("title"):
        csl["title"] = item["title"]
    if authors:
        csl["author"] = [{"literal": name} for name in authors]
    if year:
        csl["issued"] = {"date-parts": [[year]]}
    container = (item.get("primary_location") or {}).get("source") or {}
    if container.get("display_name"):
        csl["container-title"] = container["display_name"]
    if item.get("doi"):
        csl["DOI"] = item["doi"].removeprefix("https://doi.org/")
    return Work(
        external_id=item["id"],
        source=ExternalSource.OPENALEX,
        title=item.get("title") or "",
        authors=authors,
        year=year,
        url=item.get("doi") or item["id"],
        csl=csl,
        abstract=reconstruct_abstract(item.get("abstract_inverted_index")),
        method=SearchMethod.KEYWORD,
    )


class OpenAlexClient:
    def __init__(
        self,
        api_key: str,
        limiter: RateLimiter | None = None,
        base_url: str = BASE_URL,
        client: httpx.AsyncClient | None = None,
    ):
        self._api_key = api_key
        self._limiter = limiter or RateLimiter(rate_per_sec=5.0)
        self._base_url = base_url
        self._client = client or httpx.AsyncClient(timeout=30)

    def _params(self, **extra) -> dict:
        params = dict(extra)
        if self._api_key:
            params["api_key"] = self._api_key
        return params

    async def search(self, query: str, per_page: int = 10) -> list[Work]:
        data = await get_json(
            self._client,
            f"{self._base_url}/works",
            limiter=self._limiter,
            params=self._params(search=query, per_page=per_page),
        )
        return [_to_work(item) for item in data.get("results", [])]

    async def fetch_by_doi(self, doi: str) -> Work | None:
        try:
            data = await get_json(
                self._client,
                f"{self._base_url}/works/doi:{doi}",
                limiter=self._limiter,
                params=self._params(),
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        return _to_work(data)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_openalex.py -v`
Expected: `5 passed`. Then `uv run ruff check .` (clean).

- [ ] **Step 5: Commit**

```bash
git add backend/app/external/models.py backend/app/external/openalex.py backend/tests/test_openalex.py
git commit -m "feat: OpenAlex client — Work model, keyword-tagged search, abstract reconstruction"
```

---

### Task 3: Semantic Scholar client

**Files:**
- Create: `backend/app/external/semantic_scholar.py`
- Test: `backend/tests/test_semantic_scholar.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_semantic_scholar.py`:

```python
import respx
from httpx import Response

from app.external.http import RateLimiter
from app.external.semantic_scholar import SemanticScholarClient

S2_PAPER = {
    "paperId": "abc123",
    "title": "Prior Work",
    "year": 2019,
    "authors": [{"name": "Grace Hopper"}, {"name": "Ada Lovelace"}],
    "abstract": "We study things.",
    "url": "https://www.semanticscholar.org/paper/abc123",
    "externalIds": {"DOI": "10.1234/example"},
    "venue": "Journal of Things",
}


def _client() -> SemanticScholarClient:
    return SemanticScholarClient(api_key="s2-key", limiter=RateLimiter(rate_per_sec=1000.0))


@respx.mock
async def test_search_normalizes_to_work():
    route = respx.get("https://api.semanticscholar.org/graph/v1/paper/search").mock(
        return_value=Response(200, json={"data": [S2_PAPER]})
    )
    [work] = await _client().search("prior work")
    assert work.external_id == "abc123"
    assert work.source == "semantic_scholar"
    assert work.authors == ["Grace Hopper", "Ada Lovelace"]
    assert work.abstract == "We study things."
    assert work.method == "relevance"
    assert work.csl["DOI"] == "10.1234/example"
    assert work.csl["container-title"] == "Journal of Things"
    assert route.calls.last.request.headers["x-api-key"] == "s2-key"


@respx.mock
async def test_fetch_by_doi_returns_none_on_404():
    respx.get("https://api.semanticscholar.org/graph/v1/paper/DOI:10.9/x").mock(
        return_value=Response(404)
    )
    assert await _client().fetch_by_doi("10.9/x") is None


@respx.mock
async def test_no_api_key_sends_no_header():
    route = respx.get("https://api.semanticscholar.org/graph/v1/paper/search").mock(
        return_value=Response(200, json={"data": []})
    )
    client = SemanticScholarClient(api_key="", limiter=RateLimiter(rate_per_sec=1000.0))
    assert await client.search("anything") == []
    assert "x-api-key" not in route.calls.last.request.headers
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_semantic_scholar.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.external.semantic_scholar'`

- [ ] **Step 3: Write the implementation**

`backend/app/external/semantic_scholar.py`:

```python
"""Semantic Scholar client (secondary). Free key -> 1 req/s dedicated.

Results carry method="relevance" (S2 relevance search; not embedding-based
unless we explicitly use SPECTER endpoints — we don't yet)."""

import httpx

from app.external.http import RateLimiter, get_json
from app.external.models import SearchMethod, Work
from app.ir.models import ExternalSource

BASE_URL = "https://api.semanticscholar.org/graph/v1"
FIELDS = "title,year,authors,abstract,externalIds,url,venue"


def _to_work(item: dict) -> Work:
    authors = [a["name"] for a in item.get("authors", []) if a.get("name")]
    year = item.get("year")
    doi = (item.get("externalIds") or {}).get("DOI")
    csl: dict = {"type": "article-journal"}
    if item.get("title"):
        csl["title"] = item["title"]
    if authors:
        csl["author"] = [{"literal": name} for name in authors]
    if year:
        csl["issued"] = {"date-parts": [[year]]}
    if item.get("venue"):
        csl["container-title"] = item["venue"]
    if doi:
        csl["DOI"] = doi
    return Work(
        external_id=item["paperId"],
        source=ExternalSource.SEMANTIC_SCHOLAR,
        title=item.get("title") or "",
        authors=authors,
        year=year,
        url=item.get("url"),
        csl=csl,
        abstract=item.get("abstract"),
        method=SearchMethod.RELEVANCE,
    )


class SemanticScholarClient:
    def __init__(
        self,
        api_key: str,
        limiter: RateLimiter | None = None,
        base_url: str = BASE_URL,
        client: httpx.AsyncClient | None = None,
    ):
        self._api_key = api_key
        self._limiter = limiter or RateLimiter(rate_per_sec=1.0)  # S2: 1 req/s with key
        self._base_url = base_url
        self._client = client or httpx.AsyncClient(timeout=30)

    def _headers(self) -> dict:
        return {"x-api-key": self._api_key} if self._api_key else {}

    async def search(self, query: str, limit: int = 10) -> list[Work]:
        data = await get_json(
            self._client,
            f"{self._base_url}/paper/search",
            limiter=self._limiter,
            params={"query": query, "limit": limit, "fields": FIELDS},
            headers=self._headers(),
        )
        return [_to_work(item) for item in data.get("data", [])]

    async def fetch_by_doi(self, doi: str) -> Work | None:
        try:
            data = await get_json(
                self._client,
                f"{self._base_url}/paper/DOI:{doi}",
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

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_semantic_scholar.py -v`
Expected: `3 passed`. Full suite: `uv run pytest -q` → 53 passed. `uv run ruff check .` clean.

- [ ] **Step 5: Commit**

```bash
git add backend/app/external/semantic_scholar.py backend/tests/test_semantic_scholar.py
git commit -m "feat: Semantic Scholar client — relevance-tagged search + DOI fetch"
```

---

### Task 4: SQLite foundation + WorkCache

**Files:**
- Modify: `backend/app/config.py` (add `db_path`)
- Create: `backend/app/store/__init__.py` (empty)
- Create: `backend/app/store/db.py`
- Create: `backend/app/store/work_cache.py`
- Test: `backend/tests/test_work_cache.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_work_cache.py`:

```python
from app.external.models import Work
from app.store.db import connect
from app.store.work_cache import WorkCache


def make_work(external_id: str = "https://openalex.org/W1") -> Work:
    return Work(
        external_id=external_id,
        source="openalex",
        title="Prior Work",
        authors=["Grace Hopper"],
        year=2019,
        url="https://doi.org/10.1234/example",
        csl={"type": "article-journal", "title": "Prior Work"},
        abstract="We study things.",
        method="keyword",
    )


def test_get_returns_none_when_missing(tmp_path):
    cache = WorkCache(connect(str(tmp_path / "t.db")))
    assert cache.get("doi:10.9/x") is None


def test_put_then_get_round_trips(tmp_path):
    cache = WorkCache(connect(str(tmp_path / "t.db")))
    work = make_work()
    cache.put("doi:10.1234/example", work)
    assert cache.get("doi:10.1234/example") == work


def test_put_overwrites_existing(tmp_path):
    cache = WorkCache(connect(str(tmp_path / "t.db")))
    cache.put("k", make_work())
    newer = make_work().model_copy(update={"title": "Newer"})
    cache.put("k", newer)
    assert cache.get("k").title == "Newer"


def test_cache_persists_across_connections(tmp_path):
    db = str(tmp_path / "t.db")
    WorkCache(connect(db)).put("k", make_work())
    assert WorkCache(connect(db)).get("k") is not None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_work_cache.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.store'`

- [ ] **Step 3: Write the implementation**

Add to `backend/app/config.py`, inside `Settings` after `grobid_url`:

```python
    db_path: str = "data/app.db"
```

`backend/app/store/__init__.py`: empty file.

`backend/app/store/db.py`:

```python
"""SQLite connection + schema.

The IR is blob-by-id (whole-document JSON, one row per paper); caches are KV
point lookups (DESIGN_DECISIONS §7). SQLite is the faithful dev stand-in for
Postgres+JSONB.
"""

import pathlib
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS papers (
    id         TEXT PRIMARY KEY,
    filename   TEXT NOT NULL,
    status     TEXT NOT NULL,
    error      TEXT,
    ir         TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS work_cache (
    key        TEXT PRIMARY KEY,
    work       TEXT NOT NULL,
    fetched_at TEXT DEFAULT CURRENT_TIMESTAMP
);
"""


def connect(db_path: str) -> sqlite3.Connection:
    path = pathlib.Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn
```

`backend/app/store/work_cache.py`:

```python
"""Cross-document work cache (DESIGN_DECISIONS §5.1).

Keyed by cache key string — canonically the work's external id; resolve also
stores `doi:<doi>` alias rows so repeat lookups skip the network entirely.
"""

import sqlite3

from app.external.models import Work


class WorkCache:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def get(self, key: str) -> Work | None:
        row = self._conn.execute(
            "SELECT work FROM work_cache WHERE key = ?", (key,)
        ).fetchone()
        return Work.model_validate_json(row[0]) if row else None

    def put(self, key: str, work: Work) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO work_cache (key, work) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET work = excluded.work, "
                "fetched_at = CURRENT_TIMESTAMP",
                (key, work.model_dump_json()),
            )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_work_cache.py tests/test_config.py -v`
Expected: `5 passed`. Then `uv run ruff check .` clean.

- [ ] **Step 5: Add `backend/data/` to gitignore and commit**

Append `backend/data/` to the root `.gitignore` (keep existing lines).

```bash
git add backend/app/config.py backend/app/store/ backend/tests/test_work_cache.py .gitignore
git commit -m "feat: SQLite foundation — schema, connection, WorkCache"
```

---

### Task 5: Resolve stage

**Files:**
- Create: `backend/app/external/resolve.py`
- Test: `backend/tests/test_resolve.py`

Resolve is its own stage (DESIGN_DECISIONS §1.5): DOI-exact first (OpenAlex, then S2), else title search scored by title similarity + year + first-author. Fills `Reference.resolution`; never mutates `ref.csl` (canonical metadata lives in WorkCache). Unresolved is surfaced, not hidden. Tests use fake clients — no network, no respx.

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_resolve.py`:

```python
from app.external.models import Work
from app.external.resolve import RESOLVE_THRESHOLD, match_confidence, resolve_references
from app.store.db import connect
from app.store.work_cache import WorkCache
from tests.helpers import make_document, make_reference


def make_work(**overrides) -> Work:
    base = dict(
        external_id="https://openalex.org/W1",
        source="openalex",
        title="Prior Work",
        authors=["Grace Hopper"],
        year=2019,
        url="https://doi.org/10.1234/example",
        csl={"type": "article-journal", "title": "Prior Work"},
        method="keyword",
    )
    base.update(overrides)
    return Work(**base)


class FakeClient:
    def __init__(self, by_doi=None, search_results=None):
        self._by_doi = by_doi or {}
        self._search = search_results or []
        self.doi_calls: list[str] = []
        self.search_calls: list[str] = []

    async def fetch_by_doi(self, doi):
        self.doi_calls.append(doi)
        return self._by_doi.get(doi)

    async def search(self, query, **kwargs):
        self.search_calls.append(query)
        return self._search


def _cache(tmp_path) -> WorkCache:
    return WorkCache(connect(str(tmp_path / "t.db")))


async def test_doi_match_resolves_via_openalex(tmp_path):
    doc = make_document()
    doc.references[0].csl["DOI"] = "10.1234/example"
    openalex = FakeClient(by_doi={"10.1234/example": make_work()})
    s2 = FakeClient()
    await resolve_references(doc, openalex, s2, _cache(tmp_path))
    res = doc.references[0].resolution
    assert res.status == "resolved"
    assert res.source == "openalex"
    assert res.matched_id == "https://openalex.org/W1"
    assert res.url == "https://doi.org/10.1234/example"
    assert res.match_confidence >= 0.9
    assert s2.doi_calls == []  # primary hit, secondary never called


async def test_doi_falls_back_to_s2(tmp_path):
    doc = make_document()
    doc.references[0].csl["DOI"] = "10.1234/example"
    s2_work = make_work(external_id="abc123", source="semantic_scholar")
    await resolve_references(
        doc, FakeClient(), FakeClient(by_doi={"10.1234/example": s2_work}), _cache(tmp_path)
    )
    res = doc.references[0].resolution
    assert res.status == "resolved"
    assert res.source == "semantic_scholar"


async def test_title_search_resolves_good_match(tmp_path):
    doc = make_document()  # ref-0: "Prior Work", Hopper, 2019, no DOI in helper csl... has no DOI key
    doc.references[0].csl.pop("DOI", None)
    openalex = FakeClient(search_results=[make_work()])
    await resolve_references(doc, openalex, FakeClient(), _cache(tmp_path))
    res = doc.references[0].resolution
    assert res.status == "resolved"
    assert res.match_confidence >= RESOLVE_THRESHOLD
    assert openalex.search_calls == ["Prior Work"]


async def test_poor_match_stays_unresolved_with_score(tmp_path):
    doc = make_document()
    doc.references[0].csl.pop("DOI", None)
    wrong = make_work(title="Completely Different Subject", authors=["Nobody"], year=1971)
    await resolve_references(doc, FakeClient(search_results=[wrong]),
                             FakeClient(search_results=[wrong]), _cache(tmp_path))
    res = doc.references[0].resolution
    assert res.status == "unresolved"
    assert res.matched_id is None
    assert res.match_confidence is not None  # best score surfaced honestly


async def test_unparseable_reference_marked_unresolved(tmp_path):
    doc = make_document()
    doc.references[0].parse_status = "unparseable"
    doc.references[0].csl = {}
    await resolve_references(doc, FakeClient(), FakeClient(), _cache(tmp_path))
    assert doc.references[0].resolution.status == "unresolved"


async def test_doi_cache_hit_skips_network(tmp_path):
    cache = _cache(tmp_path)
    cache.put("doi:10.1234/example", make_work())
    doc = make_document()
    doc.references[0].csl["DOI"] = "10.1234/example"
    openalex = FakeClient()
    await resolve_references(doc, openalex, FakeClient(), cache)
    assert doc.references[0].resolution.status == "resolved"
    assert openalex.doi_calls == []  # served from cache


def test_match_confidence_scores_sanely():
    ref_csl = {
        "title": "Prior Work",
        "author": [{"family": "Hopper", "given": "G."}],
        "issued": {"date-parts": [[2019]]},
    }
    good = match_confidence(ref_csl, make_work())
    bad = match_confidence(
        ref_csl, make_work(title="Unrelated Topic Entirely", authors=["Nobody"], year=1971)
    )
    assert good > 0.9
    assert bad < 0.4
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_resolve.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.external.resolve'`

- [ ] **Step 3: Write the implementation**

`backend/app/external/resolve.py`:

```python
"""Resolve stage: match each parsed reference to a real external record.

DOI-exact first (OpenAlex primary, S2 secondary), else title search scored by
title similarity + year + first-author overlap. Fills Reference.resolution;
NEVER mutates ref.csl — canonical metadata lives in WorkCache rows keyed by
the matched external id. Unresolved is surfaced with its best score, not
hidden (DESIGN_DECISIONS §1.5, §7.5).
"""

from difflib import SequenceMatcher

from app.external.models import Work
from app.ir.models import Document, Reference, ResolutionStatus
from app.store.work_cache import WorkCache

RESOLVE_THRESHOLD = 0.7
DOI_CONFIDENCE = 0.95


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def match_confidence(ref_csl: dict, work: Work) -> float:
    title_score = SequenceMatcher(
        None, _norm(ref_csl.get("title", "")), _norm(work.title)
    ).ratio()
    ref_year = (ref_csl.get("issued") or {}).get("date-parts", [[None]])[0][0]
    year_score = 1.0 if ref_year is not None and ref_year == work.year else 0.0
    families = [a.get("family", "") for a in ref_csl.get("author", []) if a.get("family")]
    author_score = 0.0
    if families and work.authors:
        first = families[0].lower()
        author_score = 1.0 if any(first in name.lower() for name in work.authors) else 0.0
    return round(0.6 * title_score + 0.2 * year_score + 0.2 * author_score, 3)


async def resolve_references(
    doc: Document, openalex, s2, cache: WorkCache
) -> None:
    for ref in doc.references:
        if ref.parse_status != "parsed":
            ref.resolution.status = ResolutionStatus.UNRESOLVED
            continue
        await _resolve_one(ref, openalex, s2, cache)


async def _resolve_one(ref: Reference, openalex, s2, cache: WorkCache) -> None:
    doi = ref.csl.get("DOI")
    if doi:
        work = await _by_doi(doi, openalex, s2, cache)
        if work is not None:
            _fill(ref, work, DOI_CONFIDENCE)
            return

    title = ref.csl.get("title")
    if not title:
        ref.resolution.status = ResolutionStatus.UNRESOLVED
        return

    best: Work | None = None
    best_score = 0.0
    for client in (openalex, s2):
        for work in await client.search(title):
            score = match_confidence(ref.csl, work)
            if score > best_score:
                best, best_score = work, score
        if best_score >= RESOLVE_THRESHOLD:
            break  # primary already found a confident match

    if best is not None and best_score >= RESOLVE_THRESHOLD:
        cache.put(best.external_id, best)
        _fill(ref, best, best_score)
    else:
        ref.resolution.status = ResolutionStatus.UNRESOLVED
        ref.resolution.match_confidence = round(best_score, 3) if best is not None else None


async def _by_doi(doi: str, openalex, s2, cache: WorkCache) -> Work | None:
    key = f"doi:{doi.lower()}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    work = await openalex.fetch_by_doi(doi) or await s2.fetch_by_doi(doi)
    if work is not None:
        cache.put(key, work)
        cache.put(work.external_id, work)
    return work


def _fill(ref: Reference, work: Work, confidence: float) -> None:
    ref.resolution.status = ResolutionStatus.RESOLVED
    ref.resolution.source = work.source
    ref.resolution.matched_id = work.external_id
    ref.resolution.url = work.url
    ref.resolution.match_confidence = confidence
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_resolve.py -v`
Expected: `7 passed`. Full suite `uv run pytest -q` green; `uv run ruff check .` clean.

- [ ] **Step 5: Commit**

```bash
git add backend/app/external/resolve.py backend/tests/test_resolve.py
git commit -m "feat: resolve stage — DOI-exact + scored title match, WorkCache-backed"
```

---

### Task 6: PaperStore (whole-IR persistence + status)

**Files:**
- Create: `backend/app/store/papers.py`
- Test: `backend/tests/test_paper_store.py`

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_paper_store.py`:

```python
from app.store.db import connect
from app.store.papers import PaperStatus, PaperStore
from tests.helpers import make_document


def _store(tmp_path) -> PaperStore:
    return PaperStore(connect(str(tmp_path / "t.db")))


def test_get_unknown_returns_none(tmp_path):
    assert _store(tmp_path).get("nope") is None


def test_create_then_get(tmp_path):
    store = _store(tmp_path)
    store.create("p1", "tiny.pdf")
    record = store.get("p1")
    assert record.id == "p1"
    assert record.filename == "tiny.pdf"
    assert record.status == PaperStatus.PARSING
    assert record.error is None


def test_save_and_load_ir_round_trips(tmp_path):
    store = _store(tmp_path)
    store.create("p1", "tiny.pdf")
    doc = make_document()
    store.save_ir("p1", doc)
    assert store.load_ir("p1") == doc


def test_status_transitions_and_failure(tmp_path):
    store = _store(tmp_path)
    store.create("p1", "tiny.pdf")
    store.set_status("p1", PaperStatus.RESOLVING)
    assert store.get("p1").status == PaperStatus.RESOLVING
    store.set_status("p1", PaperStatus.FAILED, error="GROBID unreachable")
    record = store.get("p1")
    assert record.status == PaperStatus.FAILED
    assert "GROBID" in record.error


def test_load_ir_none_before_save(tmp_path):
    store = _store(tmp_path)
    store.create("p1", "tiny.pdf")
    assert store.load_ir("p1") is None
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_paper_store.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.store.papers'`

- [ ] **Step 3: Write the implementation**

`backend/app/store/papers.py`:

```python
"""Paper sessions: whole-IR-as-JSON, one row per paper (DESIGN_DECISIONS §7)."""

import sqlite3
from enum import StrEnum

from pydantic import BaseModel

from app.ir.models import Document


class PaperStatus(StrEnum):
    PARSING = "parsing"
    RESOLVING = "resolving"
    READY = "ready"
    FAILED = "failed"


class PaperRecord(BaseModel):
    id: str
    filename: str
    status: PaperStatus
    error: str | None = None


class PaperStore:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def create(self, paper_id: str, filename: str) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO papers (id, filename, status) VALUES (?, ?, ?)",
                (paper_id, filename, PaperStatus.PARSING),
            )

    def set_status(
        self, paper_id: str, status: PaperStatus, error: str | None = None
    ) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE papers SET status = ?, error = ? WHERE id = ?",
                (status, error, paper_id),
            )

    def save_ir(self, paper_id: str, doc: Document) -> None:
        with self._conn:
            self._conn.execute(
                "UPDATE papers SET ir = ? WHERE id = ?",
                (doc.model_dump_json(), paper_id),
            )

    def get(self, paper_id: str) -> PaperRecord | None:
        row = self._conn.execute(
            "SELECT id, filename, status, error FROM papers WHERE id = ?", (paper_id,)
        ).fetchone()
        if row is None:
            return None
        return PaperRecord(id=row[0], filename=row[1], status=row[2], error=row[3])

    def load_ir(self, paper_id: str) -> Document | None:
        row = self._conn.execute(
            "SELECT ir FROM papers WHERE id = ?", (paper_id,)
        ).fetchone()
        if row is None or row[0] is None:
            return None
        return Document.model_validate_json(row[0])
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_paper_store.py -v`
Expected: `5 passed`. `uv run ruff check .` clean.

- [ ] **Step 5: Commit**

```bash
git add backend/app/store/papers.py backend/tests/test_paper_store.py
git commit -m "feat: PaperStore — whole-IR persistence with status lifecycle"
```

---

### Task 7: View model

**Files:**
- Create: `backend/app/api/__init__.py` (empty)
- Create: `backend/app/api/viewmodel.py`
- Test: `backend/tests/test_viewmodel.py`

The view model is assembled per request from the IR (SYSTEM_DESIGN §4.5): body walk injects citeproc labels at citation runs; references carry parse + resolution state; the ParseReport rides along verbatim. Never stored.

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_viewmodel.py`:

```python
from app.api.viewmodel import build_view
from tests.helpers import make_document, make_reference


def test_text_and_citation_runs_with_labels():
    vm = build_view(make_document(), "ieee")
    runs = vm.sections[0].blocks[0].runs
    assert [r.kind for r in runs] == ["text", "citation", "text"]
    assert runs[0].text == "Prior work exists "
    assert runs[1].citation_id == "cit-0"
    assert "1" in runs[1].label
    assert runs[1].reference_ids == ["ref-0"]


def test_reference_vm_carries_parse_and_resolution_state():
    doc = make_document()
    doc.references.append(make_reference("ref-1", title="Never Cited"))
    vm = build_view(doc, "ieee")
    by_id = {r.id: r for r in vm.references}
    assert by_id["ref-0"].cited is True
    assert by_id["ref-1"].cited is False  # uncited stays VISIBLE in the list
    assert by_id["ref-0"].title == "Prior Work"
    assert by_id["ref-0"].year == 2019
    assert by_id["ref-0"].resolution.status == "pending"


def test_bibliography_and_report_included():
    vm = build_view(make_document(), "ieee")
    assert len(vm.bibliography) == 1
    assert vm.parse_report.overall_confidence == 0.0  # raw report from the doc
    assert vm.style == "ieee"
    assert vm.title == "A Tiny Paper"


def test_apa_style_changes_labels():
    vm = build_view(make_document(), "apa")
    label = vm.sections[0].blocks[0].runs[1].label
    assert "Hopper" in label and "2019" in label
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_viewmodel.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.api'`

- [ ] **Step 3: Write the implementation**

`backend/app/api/__init__.py`: empty file.

`backend/app/api/viewmodel.py`:

```python
"""View model: assembled per request from the IR — never stored (SYSTEM_DESIGN §4.5).

Body renders by walking inline nodes (TextRun -> text, CitationNode -> the
citeproc label for its reference). Uncited references remain visible in the
reference list (decision 2026-06-10) even though the rendered bibliography is
cited-only.
"""

from typing import Literal

from pydantic import BaseModel

from app.ir.models import Document, ParseReport, ParseStatus, Resolution
from app.references.render import render_document


class RunVM(BaseModel):
    kind: Literal["text", "citation"]
    text: str | None = None
    citation_id: str | None = None
    label: str | None = None
    reference_ids: list[str] | None = None


class BlockVM(BaseModel):
    id: str
    runs: list[RunVM]


class SectionVM(BaseModel):
    id: str
    heading: str
    blocks: list[BlockVM]


class ReferenceVM(BaseModel):
    id: str
    raw_string: str
    title: str | None = None
    year: int | None = None
    parse_status: ParseStatus
    parse_confidence: float
    cited: bool
    resolution: Resolution


class PaperVM(BaseModel):
    title: str
    authors: list[str]
    abstract: str
    style: str
    sections: list[SectionVM]
    references: list[ReferenceVM]
    bibliography: list[str]
    parse_report: ParseReport


def build_view(doc: Document, style: str) -> PaperVM:
    rendered = render_document(doc, style)
    anchors = {c.id: c for c in doc.citations}
    cited_ref_ids = {rid for c in doc.citations for rid in c.reference_ids}

    sections = []
    for section in doc.sections:
        blocks = []
        for block in section.blocks:
            runs = []
            for node in block.content:
                if node.kind == "text":
                    runs.append(RunVM(kind="text", text=node.text))
                else:
                    anchor = anchors.get(node.citation_id)
                    runs.append(
                        RunVM(
                            kind="citation",
                            citation_id=node.citation_id,
                            label=rendered.labels.get(node.citation_id, "[?]"),
                            reference_ids=anchor.reference_ids if anchor else [],
                        )
                    )
            blocks.append(BlockVM(id=block.id, runs=runs))
        sections.append(SectionVM(id=section.id, heading=section.heading, blocks=blocks))

    references = [
        ReferenceVM(
            id=ref.id,
            raw_string=ref.raw_string,
            title=ref.csl.get("title"),
            year=((ref.csl.get("issued") or {}).get("date-parts") or [[None]])[0][0],
            parse_status=ref.parse_status,
            parse_confidence=ref.parse_confidence,
            cited=ref.id in cited_ref_ids,
            resolution=ref.resolution,
        )
        for ref in doc.references
    ]

    return PaperVM(
        title=doc.metadata.title,
        authors=doc.metadata.authors,
        abstract=doc.metadata.abstract,
        style=style,
        sections=sections,
        references=references,
        bibliography=rendered.bibliography,
        parse_report=doc.parse_report,
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_viewmodel.py -v`
Expected: `4 passed`. `uv run ruff check .` clean.

- [ ] **Step 5: Commit**

```bash
git add backend/app/api/ backend/tests/test_viewmodel.py
git commit -m "feat: per-request view model — body walk with citeproc labels"
```

---

### Task 8: Upload/status/view API + app wiring

**Files:**
- Create: `backend/app/api/papers.py`
- Modify: `backend/app/main.py` (full replacement below)
- Test: `backend/tests/test_api_papers.py`

Background processing: parse → save IR → eager resolve → save IR → ready; any failure lands in status=failed with the error message (honest, never stuck in "parsing"). Starlette's TestClient executes background tasks before the response returns, so tests see the final status without sleeping.

- [ ] **Step 1: Write the failing tests**

`backend/tests/test_api_papers.py`:

```python
import pathlib

import respx
from fastapi.testclient import TestClient
from httpx import Response

from app.config import Settings
from app.main import create_app

MINIMAL = (
    pathlib.Path(__file__).parent / "fixtures" / "tei" / "minimal.tei.xml"
).read_text()


class NoResultsClient:
    async def search(self, query, **kwargs):
        return []

    async def fetch_by_doi(self, doi):
        return None


def _client(tmp_path) -> TestClient:
    settings = Settings(
        _env_file=None, grobid_url="http://grobid.test", db_path=str(tmp_path / "t.db")
    )
    app = create_app(settings, openalex=NoResultsClient(), s2=NoResultsClient())
    return TestClient(app)


@respx.mock
def test_upload_process_and_view(tmp_path):
    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(200, text=MINIMAL)
    )
    client = _client(tmp_path)
    resp = client.post(
        "/api/papers", files={"file": ("tiny.pdf", b"%PDF-fake", "application/pdf")}
    )
    assert resp.status_code == 200
    paper_id = resp.json()["id"]

    body = client.get(f"/api/papers/{paper_id}").json()
    assert body["status"] == "ready"
    assert body["filename"] == "tiny.pdf"
    paper = body["paper"]
    assert paper["title"] == "A Tiny Paper"
    assert paper["references"][0]["resolution"]["status"] == "unresolved"  # fakes find nothing
    assert paper["bibliography"]
    citation_runs = [
        r for b in paper["sections"][0]["blocks"] for r in b["runs"] if r["kind"] == "citation"
    ]
    assert citation_runs and citation_runs[0]["label"]


@respx.mock
def test_grobid_failure_surfaces_as_failed(tmp_path):
    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(500, text="boom")
    )
    client = _client(tmp_path)
    paper_id = client.post(
        "/api/papers", files={"file": ("x.pdf", b"%PDF", "application/pdf")}
    ).json()["id"]
    body = client.get(f"/api/papers/{paper_id}").json()
    assert body["status"] == "failed"
    assert "GROBID" in body["error"]
    assert body["paper"] is None


def test_unknown_paper_returns_404(tmp_path):
    assert _client(tmp_path).get("/api/papers/nope").status_code == 404


@respx.mock
def test_style_query_switches_rendering(tmp_path):
    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(200, text=MINIMAL)
    )
    client = _client(tmp_path)
    paper_id = client.post(
        "/api/papers", files={"file": ("tiny.pdf", b"%PDF", "application/pdf")}
    ).json()["id"]
    paper = client.get(f"/api/papers/{paper_id}?style=apa").json()["paper"]
    runs = [r for b in paper["sections"][0]["blocks"] for r in b["runs"]]
    citation_run = next(r for r in runs if r["kind"] == "citation")
    assert "Hopper" in citation_run["label"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `cd backend && uv run pytest tests/test_api_papers.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.api.papers'`

- [ ] **Step 3: Write the implementation**

`backend/app/api/papers.py`:

```python
"""Papers API: upload -> background parse+resolve -> poll status -> view model."""

import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, UploadFile
from pydantic import BaseModel

from app.api.viewmodel import PaperVM, build_view
from app.external.resolve import resolve_references
from app.parser.grobid import GrobidError
from app.parser.pipeline import parse_pdf
from app.store.papers import PaperStatus

router = APIRouter(prefix="/api/papers", tags=["papers"])


class UploadResponse(BaseModel):
    id: str
    status: PaperStatus


class PaperResponse(BaseModel):
    id: str
    filename: str
    status: PaperStatus
    error: str | None = None
    paper: PaperVM | None = None


@router.post("", response_model=UploadResponse)
async def upload_paper(
    file: UploadFile, background: BackgroundTasks, request: Request
) -> UploadResponse:
    pdf_bytes = await file.read()
    filename = file.filename or "paper.pdf"
    paper_id = uuid.uuid4().hex
    state = request.app.state
    state.papers.create(paper_id, filename)
    background.add_task(process_paper, paper_id, pdf_bytes, filename, state)
    return UploadResponse(id=paper_id, status=PaperStatus.PARSING)


@router.get("/{paper_id}", response_model=PaperResponse)
async def get_paper(paper_id: str, request: Request, style: str = "ieee") -> PaperResponse:
    state = request.app.state
    record = state.papers.get(paper_id)
    if record is None:
        raise HTTPException(status_code=404, detail="unknown paper id")
    paper = None
    if record.status == PaperStatus.READY:
        doc = state.papers.load_ir(paper_id)
        if doc is not None:
            paper = build_view(doc, style)
    return PaperResponse(
        id=record.id,
        filename=record.filename,
        status=record.status,
        error=record.error,
        paper=paper,
    )


async def process_paper(paper_id: str, pdf_bytes: bytes, filename: str, state) -> None:
    papers = state.papers
    try:
        doc = await parse_pdf(pdf_bytes, filename, state.settings)
        papers.save_ir(paper_id, doc)
        papers.set_status(paper_id, PaperStatus.RESOLVING)
        await resolve_references(doc, state.openalex, state.s2, state.work_cache)
        papers.save_ir(paper_id, doc)
        papers.set_status(paper_id, PaperStatus.READY)
    except GrobidError as exc:
        papers.set_status(paper_id, PaperStatus.FAILED, error=str(exc))
    except Exception as exc:  # noqa: BLE001 — surfaced honestly, never stuck in "parsing"
        papers.set_status(paper_id, PaperStatus.FAILED, error=f"unexpected error: {exc}")
```

`backend/app/main.py` (full replacement):

```python
from fastapi import FastAPI

from app.api.papers import router as papers_router
from app.config import Settings
from app.external.openalex import OpenAlexClient
from app.external.semantic_scholar import SemanticScholarClient
from app.store.db import connect
from app.store.papers import PaperStore
from app.store.work_cache import WorkCache


def create_app(
    settings: Settings | None = None, *, openalex=None, s2=None
) -> FastAPI:
    settings = settings or Settings()
    app = FastAPI(title="Paper Improvement Agent")

    conn = connect(settings.db_path)
    app.state.settings = settings
    app.state.papers = PaperStore(conn)
    app.state.work_cache = WorkCache(conn)
    app.state.openalex = openalex or OpenAlexClient(settings.openalex_api_key)
    app.state.s2 = s2 or SemanticScholarClient(settings.semantic_scholar_api_key)

    @app.get("/api/health")
    def health() -> dict:
        return {"status": "ok"}

    app.include_router(papers_router)
    return app


app = create_app()
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `cd backend && uv run pytest tests/test_api_papers.py tests/test_health.py -v`
Expected: `5 passed` (the pre-existing health test must still pass). Full suite green; `uv run ruff check .` clean. Note: `create_app()` at module import creates `backend/data/app.db` — gitignored in Task 4.

- [ ] **Step 5: Commit**

```bash
git add backend/app/api/papers.py backend/app/main.py backend/tests/test_api_papers.py
git commit -m "feat: papers API — upload, background parse+resolve, status, view"
```

---

### Task 9: Frontend API client + dev proxy

**Files:**
- Modify: `frontend/vite.config.ts` (full replacement below)
- Create: `frontend/src/api/types.ts`
- Create: `frontend/src/api/client.ts`

No test framework on the frontend (per spec: tests-alongside not required for UI; `tsc -b` via `npm run build` is the check).

- [ ] **Step 1: Replace `frontend/vite.config.ts`**

```ts
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      '/api': 'http://localhost:8000',
    },
  },
})
```

- [ ] **Step 2: Write `frontend/src/api/types.ts`** (mirrors the backend view models)

```ts
export type PaperStatus = 'parsing' | 'resolving' | 'ready' | 'failed'

export interface RunVM {
  kind: 'text' | 'citation'
  text?: string | null
  citation_id?: string | null
  label?: string | null
  reference_ids?: string[] | null
}

export interface BlockVM {
  id: string
  runs: RunVM[]
}

export interface SectionVM {
  id: string
  heading: string
  blocks: BlockVM[]
}

export interface ResolutionVM {
  status: 'pending' | 'resolved' | 'unresolved'
  source?: 'openalex' | 'semantic_scholar' | null
  matched_id?: string | null
  url?: string | null
  match_confidence?: number | null
}

export interface ReferenceVM {
  id: string
  raw_string: string
  title?: string | null
  year?: number | null
  parse_status: 'parsed' | 'unparseable'
  parse_confidence: number
  cited: boolean
  resolution: ResolutionVM
}

export interface ParseReportVM {
  overall_confidence: number
  warnings: string[]
  unparseable_refs: string[]
  suspected_missing: string[]
  low_confidence_items: string[]
}

export interface PaperVM {
  title: string
  authors: string[]
  abstract: string
  style: string
  sections: SectionVM[]
  references: ReferenceVM[]
  bibliography: string[]
  parse_report: ParseReportVM
}

export interface PaperResponse {
  id: string
  filename: string
  status: PaperStatus
  error?: string | null
  paper?: PaperVM | null
}
```

- [ ] **Step 3: Write `frontend/src/api/client.ts`**

```ts
import type { PaperResponse } from './types'

export async function uploadPaper(file: File): Promise<{ id: string }> {
  const form = new FormData()
  form.append('file', file)
  const resp = await fetch('/api/papers', { method: 'POST', body: form })
  if (!resp.ok) throw new Error(`upload failed: ${resp.status}`)
  return resp.json()
}

export async function getPaper(id: string, style: string): Promise<PaperResponse> {
  const resp = await fetch(`/api/papers/${id}?style=${encodeURIComponent(style)}`)
  if (!resp.ok) throw new Error(`fetch failed: ${resp.status}`)
  return resp.json()
}
```

- [ ] **Step 4: Verify it builds**

Run: `cd frontend && npm run build`
Expected: tsc + vite build pass (the new files compile; nothing imports them yet).

- [ ] **Step 5: Commit**

```bash
git add frontend/vite.config.ts frontend/src/api/
git commit -m "feat: frontend API client, typed view models, dev proxy"
```

---

### Task 10: App shell — upload screen + status polling

**Files:**
- Modify: `frontend/src/App.tsx` (full replacement)
- Create: `frontend/src/views/UploadView.tsx`
- Modify: `frontend/src/index.css` (full replacement)
- Delete: `frontend/src/App.css` (template leftover; remove its import too)

The first screen is the product: an upload box (per the brief). After upload, poll `getPaper` every 1.5s until ready/failed. ParseView arrives in Task 11 — until then render a placeholder `<pre>` of the title so the flow is testable end to end.

- [ ] **Step 1: Write `frontend/src/views/UploadView.tsx`**

```tsx
import { useRef, useState } from 'react'

interface Props {
  onUpload: (file: File) => void
  busy: boolean
}

export function UploadView({ onUpload, busy }: Props) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [fileName, setFileName] = useState<string | null>(null)

  return (
    <div className="upload-view">
      <h1>Paper Improvement Agent</h1>
      <p>Upload a research paper PDF to parse its structure and citations.</p>
      <input
        ref={inputRef}
        type="file"
        accept="application/pdf"
        disabled={busy}
        onChange={(e) => setFileName(e.target.files?.[0]?.name ?? null)}
      />
      <button
        disabled={busy || !fileName}
        onClick={() => {
          const file = inputRef.current?.files?.[0]
          if (file) onUpload(file)
        }}
      >
        {busy ? 'Uploading…' : 'Upload & parse'}
      </button>
    </div>
  )
}
```

- [ ] **Step 2: Replace `frontend/src/App.tsx`**

```tsx
import { useEffect, useState } from 'react'
import { getPaper, uploadPaper } from './api/client'
import type { PaperResponse } from './api/types'
import { UploadView } from './views/UploadView'

const POLL_MS = 1500

export default function App() {
  const [paperId, setPaperId] = useState<string | null>(null)
  const [style] = useState('ieee') // Task 11 adds the style picker (setStyle)
  const [response, setResponse] = useState<PaperResponse | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)

  // poll while processing; refetch on style change when ready
  useEffect(() => {
    if (!paperId) return
    let cancelled = false
    const tick = async () => {
      try {
        const resp = await getPaper(paperId, style)
        if (cancelled) return
        setResponse(resp)
        if (resp.status === 'parsing' || resp.status === 'resolving') {
          timer = window.setTimeout(tick, POLL_MS)
        }
      } catch (err) {
        if (!cancelled) setUploadError(String(err))
      }
    }
    let timer = window.setTimeout(tick, 0)
    return () => {
      cancelled = true
      window.clearTimeout(timer)
    }
  }, [paperId, style])

  const handleUpload = async (file: File) => {
    setUploadError(null)
    try {
      const { id } = await uploadPaper(file)
      setPaperId(id)
      setResponse(null)
    } catch (err) {
      setUploadError(String(err))
    }
  }

  if (!paperId) {
    return (
      <main>
        <UploadView onUpload={handleUpload} busy={false} />
        {uploadError && <p className="error">{uploadError}</p>}
      </main>
    )
  }

  if (!response || response.status === 'parsing' || response.status === 'resolving') {
    return (
      <main>
        <p className="status">
          {response?.status === 'resolving'
            ? 'Resolving references against OpenAlex / Semantic Scholar…'
            : 'Parsing PDF with GROBID…'}
        </p>
      </main>
    )
  }

  if (response.status === 'failed') {
    return (
      <main>
        <p className="error">Parse failed: {response.error}</p>
        <button onClick={() => setPaperId(null)}>Try another PDF</button>
      </main>
    )
  }

  // Task 11 replaces this placeholder with <ParseView/>
  return (
    <main>
      <pre>{response.paper?.title}</pre>
      <button onClick={() => setPaperId(null)}>Upload another</button>
    </main>
  )
}
```

(`style` is intentionally read-only here — Task 11 adds `setStyle` together with the picker, so `noUnusedLocals` stays satisfied at every step.)

- [ ] **Step 3: Replace `frontend/src/index.css`** and delete `frontend/src/App.css`

```css
:root {
  font-family: system-ui, -apple-system, sans-serif;
  line-height: 1.55;
  color: #1a1a1a;
  background: #fafafa;
}

main {
  max-width: 60rem;
  margin: 0 auto;
  padding: 2rem 1.5rem;
}

button {
  padding: 0.4rem 0.9rem;
  cursor: pointer;
}

.error { color: #b00020; }
.status { color: #555; font-style: italic; }
.upload-view input[type='file'] { display: block; margin: 1rem 0; }
```

Also remove the `import './App.css'` line from App.tsx (already absent in the replacement above) and `rm frontend/src/App.css`. Check `frontend/src/main.tsx` still imports `./index.css` (the template does).

- [ ] **Step 4: Verify build + manual smoke**

Run: `cd frontend && npm run build`
Expected: clean. Manual smoke (GROBID + backend running):

```bash
docker compose up -d grobid
cd backend && uv run uvicorn app.main:app --port 8000 &
cd frontend && npm run dev
```

Open http://localhost:5173, upload a real PDF (e.g. /tmp/attention.pdf), watch parsing → resolving → title placeholder appears. Kill the uvicorn background job afterwards.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/ frontend/vite.config.ts
git commit -m "feat: upload screen with background-processing status polling"
```

---

### Task 11: ParseView — structure, references, ParseReport panel

**Files:**
- Create: `frontend/src/views/ParseView.tsx`
- Modify: `frontend/src/App.tsx` (swap placeholder for ParseView)
- Modify: `frontend/src/index.css` (append styles below)

The brief: "See how it was parsed, including the structure and the extracted citations and references." ParseReport goes front and center; every resolved reference links to its real source; uncited references stay visible (decision 2026-06-10); the style picker is the user-pick fallback mandated by the brief.

- [ ] **Step 1: Write `frontend/src/views/ParseView.tsx`**

```tsx
import type { PaperVM, ReferenceVM } from '../api/types'

interface Props {
  paper: PaperVM
  style: string
  onStyleChange: (style: string) => void
  onReset: () => void
}

const STYLES = ['ieee', 'apa', 'vancouver']

export function ParseView({ paper, style, onStyleChange, onReset }: Props) {
  return (
    <div className="parse-view">
      <header>
        <h1>{paper.title}</h1>
        <p className="authors">{paper.authors.join(', ')}</p>
        <div className="toolbar">
          <label>
            Citation style:{' '}
            <select value={style} onChange={(e) => onStyleChange(e.target.value)}>
              {STYLES.map((s) => (
                <option key={s} value={s}>
                  {s.toUpperCase()}
                </option>
              ))}
            </select>
          </label>
          <button onClick={onReset}>Upload another</button>
        </div>
      </header>

      <ReportPanel paper={paper} />

      {paper.abstract && (
        <section>
          <h2>Abstract</h2>
          <p>{paper.abstract}</p>
        </section>
      )}

      {paper.sections.map((section) => (
        <section key={section.id}>
          <h2>{section.heading || '(untitled section)'}</h2>
          {section.blocks.map((block) => (
            <p key={block.id}>
              {block.runs.map((run, i) =>
                run.kind === 'text' ? (
                  <span key={i}>{run.text}</span>
                ) : (
                  <a
                    key={i}
                    className="citation"
                    href={`#${run.reference_ids?.[0] ?? ''}`}
                    title={run.reference_ids?.join(', ')}
                  >
                    {run.label}
                  </a>
                ),
              )}
            </p>
          ))}
        </section>
      ))}

      <section>
        <h2>References ({paper.references.length})</h2>
        <ul className="references">
          {paper.references.map((ref) => (
            <ReferenceItem key={ref.id} reference={ref} />
          ))}
        </ul>
      </section>

      <section>
        <h2>Bibliography ({paper.style.toUpperCase()}, cited entries)</h2>
        <ol className="bibliography">
          {paper.bibliography.map((entry, i) => (
            <li key={i}>{entry}</li>
          ))}
        </ol>
      </section>
    </div>
  )
}

function ReportPanel({ paper }: { paper: PaperVM }) {
  const r = paper.parse_report
  return (
    <aside className="report">
      <h2>Parse report</h2>
      <p>
        Overall confidence: <strong>{(r.overall_confidence * 100).toFixed(0)}%</strong>
        {' · '}unparseable: {r.unparseable_refs.length}
        {' · '}low-confidence: {r.low_confidence_items.length}
      </p>
      {r.suspected_missing.length > 0 && (
        <details open>
          <summary>Suspected missed citations ({r.suspected_missing.length})</summary>
          <ul>
            {r.suspected_missing.map((s, i) => (
              <li key={i}>{s}</li>
            ))}
          </ul>
        </details>
      )}
      {r.warnings.length > 0 && (
        <details>
          <summary>Warnings ({r.warnings.length})</summary>
          <ul>
            {r.warnings.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        </details>
      )}
    </aside>
  )
}

function ReferenceItem({ reference }: { reference: ReferenceVM }) {
  const res = reference.resolution
  return (
    <li id={reference.id}>
      <span className="ref-text">
        {reference.title ?? reference.raw_string}
        {reference.year ? ` (${reference.year})` : ''}
      </span>{' '}
      {reference.parse_status === 'unparseable' && <span className="badge bad">unparseable</span>}
      {!reference.cited && <span className="badge muted">uncited</span>}
      {res.status === 'resolved' && res.url && (
        <a className="badge ok" href={res.url} target="_blank" rel="noreferrer">
          {res.source === 'openalex' ? 'OpenAlex' : 'Semantic Scholar'}
          {typeof res.match_confidence === 'number' && ` ${(res.match_confidence * 100).toFixed(0)}%`}
        </a>
      )}
      {res.status === 'unresolved' && <span className="badge warn">unresolved</span>}
      {res.status === 'pending' && <span className="badge muted">not resolved yet</span>}
    </li>
  )
}
```

- [ ] **Step 2: Update `frontend/src/App.tsx`** — replace the final placeholder return block with:

```tsx
  return (
    <main>
      {response.paper && (
        <ParseView
          paper={response.paper}
          style={style}
          onStyleChange={setStyle}
          onReset={() => setPaperId(null)}
        />
      )}
    </main>
  )
```

and add the import at the top: `import { ParseView } from './views/ParseView'`, and change the style state line to `const [style, setStyle] = useState('ieee')` (drop the Task-10 comment). Style changes re-trigger the polling effect, which refetches once since status is `ready`.

- [ ] **Step 3: Append to `frontend/src/index.css`**

```css
.parse-view .authors { color: #555; }
.parse-view .toolbar { display: flex; gap: 1rem; align-items: center; margin: 0.5rem 0 1rem; }
.report {
  border: 1px solid #ddd;
  border-left: 4px solid #c9a227;
  background: #fff;
  padding: 0.75rem 1rem;
  margin-bottom: 1.5rem;
}
.report h2 { margin-top: 0; font-size: 1rem; }
.citation { color: #0b5cad; text-decoration: none; font-weight: 600; }
.references li, .bibliography li { margin-bottom: 0.4rem; }
.badge {
  display: inline-block;
  font-size: 0.75rem;
  padding: 0.05rem 0.45rem;
  border-radius: 999px;
  margin-left: 0.3rem;
  text-decoration: none;
}
.badge.ok { background: #e0f2e9; color: #116633; }
.badge.warn { background: #fdeccc; color: #8a5a00; }
.badge.bad { background: #fde0e0; color: #8a1010; }
.badge.muted { background: #eee; color: #666; }
```

- [ ] **Step 4: Verify build + manual smoke**

Run: `cd frontend && npm run build` → clean.
Manual smoke as in Task 10: upload a real PDF; verify sections render with clickable citation labels, the report panel shows confidence/warnings, references show resolution badges with working OpenAlex/S2 links (live keys in `.env.local` needed for real resolution), style switch re-renders labels (IEEE numbers ↔ APA author-year).

- [ ] **Step 5: Commit**

```bash
git add frontend/src/
git commit -m "feat: parse view — structure, citations, references, ParseReport panel"
```

---

### Task 12: Quickstart docs + end-to-end smoke

**Files:**
- Modify: `README.md` (append the Quickstart section below; keep existing content)

- [ ] **Step 1: Append to `README.md`**

```markdown
## Quickstart (dev)

Prereqs: Docker, uv, Node 20+.

```bash
cp .env.example .env.local       # fill in real keys (OpenAlex key required since Feb 2026)
docker compose up -d grobid      # PDF→TEI parser (first pull ~several hundred MB)
cd backend && uv sync && uv run uvicorn app.main:app --port 8000   # terminal 1
cd frontend && npm install && npm run dev                          # terminal 2
```

Open http://localhost:5173 and upload a research-paper PDF (arXiv papers work well).

- Tests: `cd backend && uv run pytest` (integration test auto-skips if GROBID is down)
- CLI parse (no UI): `cd backend && PYTHONPATH=. uv run python scripts/parse_pdf.py paper.pdf`
```

- [ ] **Step 2: Full-suite + end-to-end verification**

```bash
cd backend && uv run pytest -q && uv run ruff check .
cd frontend && npm run build
```
Then the manual flow once, with real keys in `.env.local`: upload `/tmp/attention.pdf` via the UI → parsing → resolving → parse view shows resolved references with live OpenAlex/S2 links. Record observed resolve rate (expect most of the 40 refs resolved).

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: dev quickstart for upload→parse→resolve flow"
```

---

## Done criteria for Plan 2

- Full backend suite green with no network (respx/fakes only; gated GROBID integration test unchanged).
- Upload→parse→eager-resolve→ready flow works through the API with status polling; GROBID failure lands in `failed` with the honest error.
- Real-paper smoke: most references of a real arXiv paper resolve to linkable OpenAlex/S2 records; unresolved ones display honestly with their best score.
- Parse view shows: structure with rendered citation labels, references with resolution + cited/uncited badges, bibliography, ParseReport panel; style picker switches IEEE ↔ APA labels live.
- WorkCache demonstrably absorbs repeat lookups (re-uploading the same paper hits cache for DOI lookups).

**Next:** Plan 3 (peer review pipeline — Claude step contracts, claim extraction, verify/search fan-out, findings UI).

---

## Plan 2 outcome (2026-06-10) — COMPLETE

All 13 tasks (0–12) implemented, two-stage reviewed, final whole-plan review passed.
Suite: 84 passed (no network in unit tests). Frontend builds clean with zero type drift
vs the backend wire format (verified against live JSON). Real-paper e2e: attention.pdf
upload → parsing → resolving → ready in ~35s with live keys; 36/40 references resolved
to linkable OpenAlex records; 36 WorkCache rows persisted; unresolved/uncited surfaced
honestly in the UI.

### Beyond-plan improvements landed during review loops
- Task 0 (user request): StrEnum for all status-like fields; wire format unchanged.
- OpenAlex null-author crash fixed (real API shape) + no-key test.
- Resolve: per-ref error isolation, empty date-parts guard, DOI URL-prefix normalization.
- PaperStore: rowcount guards — writes to unknown ids raise instead of silently no-op.
- View model: shared `_csl_year` guard (regression of the resolve fix caught in review).
- App shell: upload busy-state actually wired; poll failure shows an error + Start over
  instead of a silent forever-spinner.
- python-multipart dependency (UploadFile hard requirement the plan missed).

### Tech-debt register for Plan 3+ (new items; Plan 1 list still stands)
1. **Style param returns 500** on unknown style (`GET /api/papers/{id}?style=bogus`) —
   validate against known styles → 422. First chore of Plan 3.
2. **No logging** in the backend — background-task and per-ref failures are
   undiagnosable; add basic logging setup in Plan 3 (review pipeline multiplies
   failure modes).
3. Per-ref resolve failure reason not surfaced (outage vs no-match identical);
   consider a reason field on Resolution.
4. Sequential resolve ~60s worst case on S2-heavy papers → asyncio.gather per ref
   (RateLimiter already serializes per API); title-search results never check cache.
5. Single shared sqlite connection on app.state — fine for single-event-loop async;
   revisit if Plan 3 adds threads.
6. external↔store package shape: resolve imports WorkCache while work_cache imports
   Work — file-level acyclic but "external → ir only" is no longer strictly true.

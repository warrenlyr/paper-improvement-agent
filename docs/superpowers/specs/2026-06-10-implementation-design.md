# Implementation Design — Paper Improvement Agent

> Spec for the build phase. Companion to `docs/SYSTEM_DESIGN.md` (architecture) and
> `docs/DESIGN_DECISIONS.md` (decision log) — those documents are the source of truth for
> *what* the system is; this one fixes *how and in what order* we build it.
>
> Date: 2026-06-10 · Status: approved by Warren

---

## 1. Decisions made for the build

| Decision | Choice |
|---|---|
| Scope tier | **Core + stretch.** Core slice (parse → resolve → review → edit+guard → export, React UI, docker-compose) is must-have. LLM parse-repair (§3.2), LLM completeness second-opinion, and style auto-detection are clearly-marked stretch tasks. Their absence is already honest: ParseReport surfaces failures; the user picks the style. |
| Testing discipline | **TDD on core invariants** (IR models/validator, CSL round-trip, TEI→IR mapper, completeness checks, abstract reconstruction, EditOps + citation guard). Tests-alongside for API routes, store, UI. |
| Backend tooling | **uv** (pyproject.toml), FastAPI, Pydantic, pytest + respx, ruff. |
| Frontend tooling | **Vite + React + TypeScript**, in the same repo (monorepo: `backend/` + `frontend/`). |
| Build sequence | **A — foundations-first ladder**: IR + consistency validator + CSL rendering first (TDD), then parse → resolve → UI parse view → review → edit+guard → export → ship. |
| Secrets | `.env.example` committed (documentation/demo); real keys in **`.env.local`**, gitignored. Backend config (pydantic-settings) and docker-compose both read `.env.local`. |
| LaTeX export mechanics | Emit `\cite{refid}` markers + `thebibliography` whose `\bibitem` entries are **citeproc-formatted strings in citeproc order**. Numeric styles renumber natively and stay in sync because the order is citeproc's; in-text author-year visual fidelity is a stated limitation. CSL remains the only formatter — no biblatex re-formatting. |
| Async job pattern | Background task + **status polling** for parse/resolve and review. No SSE/websockets at this scale. |

Final-review notes carried into the build (none changed the architecture):

1. The optional LLM stages are the biggest 48h time risk → tiered as stretch (Phase 8).
2. citeproc-py has incomplete CSL spec coverage (disambiguation, some locales) — fine for
   APA/IEEE; isolated behind the `references` module; goes in README known limitations.
3. `InTextCitation.block_id` and the `CitationNode` in `block.content` are dual bookkeeping —
   the IR consistency validator (task 1.2) enforces their agreement explicitly.
4. Pin the exact GROBID CRF image tag in compose; note the first-pull size and the OpenAlex
   key requirement in the README.

## 2. Monorepo layout

```
paper-improvement-agent/
├── docker-compose.yml        # frontend + backend + grobid (CRF image, pinned tag)
├── .env.example              # committed; every variable, placeholder values
├── .env.local                # real keys; gitignored — read by backend + compose
├── backend/
│   ├── pyproject.toml        # uv; ruff + pytest config
│   ├── Dockerfile
│   ├── app/
│   │   ├── main.py           # FastAPI app factory
│   │   ├── api/              # routers: papers, review, commands, export
│   │   ├── ir/               # Pydantic IR models + IR consistency validator
│   │   ├── parser/           # GROBID client, TEI→IR mapper, completeness checks, ParseReport
│   │   ├── references/       # citeproc-py rendering, style select; owns CSL-JSON helpers
│   │   ├── external/         # OpenAlex + S2 clients, token-bucket throttle, abstract reconstruction
│   │   ├── agent/            # intent router, per-intent pipelines, LLM step contracts (Claude)
│   │   ├── edit/             # EditOp builders, citation-preservation validator, transactional apply
│   │   ├── export/           # IR → LaTeX
│   │   └── store/            # SQLite JSON store: paper sessions, WorkCache, ClaimVerificationCache
│   └── tests/
│       └── fixtures/         # recorded GROBID TEI, OpenAlex/S2 JSON, sample IRs
└── frontend/                 # Vite + React + TS
    └── src/
        ├── api/              # typed client; TS types mirror IR/Finding/EditOp schemas
        └── views/            # Upload, ParseView, Review, CommandDiff, Export
```

Module names mirror `SYSTEM_DESIGN.md` §6 one-to-one so the design doc doubles as the code
map. The store keeps the whole IR as one JSON blob per paper (SQLite for the build, faithful
stand-in for Postgres+JSONB per `DESIGN_DECISIONS.md` §7).

## 3. Build phases

Tasks are small (~0.5–3h) and independently verifiable. The implementation plan attaches an
explicit verify-check to each. The LLM enters at Phase 5 — everything before it is
deterministic and fixture-testable.

### Phase 0 — Scaffold
- 0.1 uv backend skeleton (FastAPI hello, pytest + ruff wired) and Vite+React+TS frontend
      skeleton; `.env.example` + `.env.local` convention; .gitignore.
- 0.2 docker-compose with the GROBID CRF container (pinned tag) up first — needed
      immediately to record parse fixtures. Backend/frontend services stubbed.

### Phase 1 — Foundations (TDD)
- 1.1 IR models as Pydantic (`Document`, `Section`, `Block`, `InlineNode`, `InTextCitation`,
      `Reference`, `Resolution`, `ParseReport`) + stable-ID helpers; JSON round-trip.
- 1.2 IR consistency validator: every `CitationNode.citation_id` ↔ `citations[]` registry ↔
      `reference_ids` exist; `block_id` agreement; orphan detection both ways.
- 1.3 `references` rendering wrapper: CSL-JSON + `.csl` style + ordered anchors →
      in-text labels + bibliography via citeproc-py. Tests: round-trip stability and
      insert-renumbering for APA + IEEE.

### Phase 2 — Parse pipeline
- 2.1 GROBID client (`processFulltextDocument`); failure surfaces as an explicit parse
      error. Record TEI fixtures from 2–3 real arXiv PDFs in different citation styles
      (numbered + author-year).
- 2.2 TEI→IR mapper, three sub-tasks, each TDD against fixtures:
      (a) body structure (sections/paragraphs → blocks),
      (b) bibliography → CSL-JSON (`raw_string` kept; unparseable → surfaced),
      (c) in-text anchors + linkage (CitationNodes spliced into block content,
          context sentence captured).
- 2.3 Deterministic completeness checks → ParseReport: marker↔reference cross-check,
      reference-count sanity, independent marker scan.

### Phase 3 — Resolve
- 3.1 `external` clients: OpenAlex + S2 search/fetch with token-bucket throttle (1 req/s S2),
      retry/backoff on 429, `method` tag on results. Tested via recorded HTTP (respx).
- 3.2 WorkCache table + OpenAlex inverted-index abstract reconstruction (TDD).
- 3.3 Resolve stage: DOI-exact match first, then title/author/year search; match confidence;
      fills `Resolution`; unresolved surfaced.

### Phase 4 — API + first UI (upload → parse view)
- 4.1 Store: SQLite paper sessions (whole-IR JSON column), load/save; cache tables.
- 4.2 API: upload endpoint → parse → eager resolve as a background job with status polling;
      get-paper endpoint returning the view model.
- 4.3 View-model assembly: walk blocks (TextRun → text, CitationNode → citeproc label) +
      bibliography (reuses 1.3).
- 4.4 Frontend: Upload screen (first screen is the product), Parse view with structure,
      references + resolution status, ParseReport panel front and center (unparseable /
      suspected-missing / warnings), style-picker fallback.

### Phase 5 — Peer review
- 5.1 Claude client + the LLM step contracts as narrow typed functions, schema-validated:
      `classify_intent`, `extract_claims`, `assess_relevance`, `verify_claim`, text drafting.
      Recorded-fixture tests per step.
- 5.2 Review pipeline (deterministic code): `extract_claims` → per-claim fan-out — cited →
      `fetch_work` + `verify_claim` (through ClaimVerificationCache); uncited →
      `search_external` + `assess_relevance`. Findings assembly; honest `unverifiable` /
      "no source found". Pipelines take LLM steps by injection → tested with fakes.
- 5.3 API: request-review endpoint (async job + polling), findings endpoint.
- 5.4 UI: run review, findings inline — every finding linked to a real source URL, `method`
      tag shown.

### Phase 6 — NL editing + citation guard
- 6.1 EditOp types + deterministic builders (`propose_add_citation`, `propose_insert`,
      `propose_rewrite`; shorten = rewrite per block; remove).
- 6.2 **Citation-preservation validator — the crown-jewel TDD suite**: before/after citation-set
      diff; anchor_map enforcement; tests for silent drop, detachment, fabricated-source
      rejection, valid splice acceptance.
- 6.3 Transactional apply: mutate IR + append op history in one commit.
- 6.4 Intent router (one `classify_intent` call) + fixed per-intent pipelines
      (add-citations(scope), shorten(scope), insert/find-support), with coded bounded retry
      (≤N) on guard violation, then honest surfacing.
- 6.5 API: command endpoint → proposed change set + diff view model; approve/reject endpoints.
- 6.6 UI: command box, diff view (prose diff + citation-set diff), approve/reject flow.

### Phase 7 — Export + ship
- 7.1 `export`: IR → LaTeX per the mechanics in §1; stated text-only limitation embedded in
      the output and README. Structural assertion tests (no LaTeX compile dependency).
- 7.2 UI: export/download.
- 7.3 Compose finalization (one-command run), README: how to run, design-doc pointers,
      OpenAlex key note, AI-use note, known limitations. Screen-recording checklist.

### Phase 8 — Stretch (only if time remains)
- S.1 Conditional LLM parse-repair (settle the confidence gating signal empirically —
      the one open item from `DESIGN_DECISIONS.md` §8).
- S.2 LLM completeness second opinion on the reference-section page.
- S.3 Style auto-detection heuristic (else user-pick stands).

## 4. Testing strategy

- **TDD (red-green)** on the invariant core listed in §1.
- **Recorded fixtures wherever the network lives**: real GROBID TEI files, real OpenAlex/S2
  JSON, recorded Claude outputs for LLM step contract tests. No live network in unit tests.
- **Dependency injection for pipelines**: review/edit pipelines receive their LLM steps as
  injected callables → tested with fakes; deterministic, no API key in CI.
- **One gated integration test**: real PDF → GROBID container → IR snapshot; auto-skipped
  when GROBID isn't running.

## 5. Out of scope (unchanged from the design docs)

Figures/tables/equations (§7.6), undo stack (designed-for, not built, §6.2), PyMuPDF degraded
parse (explicit failure instead, §2), AnyStyle fallback (deferred, §3).

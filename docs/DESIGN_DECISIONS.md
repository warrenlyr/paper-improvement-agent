# Paper Improvement Agent — Design Decisions & Options

> Living document. Records the options we considered, the decisions we made, and the
> reasoning behind them. We revisit and amend as research continues.
>
> Last updated: 2026-06-10

---

## 0. Context

Take-home assessment: build a web app where a researcher uploads a paper PDF, gets a
real peer review grounded in academic search (Semantic Scholar + OpenAlex), and can
agentically edit the paper in natural language — all while keeping citations intact.

**Grading priority (from the brief):** System design > Code quality > UX.

**Two non-negotiables:**
1. Peer review grounded in real, linkable sources — never hallucinated.
2. Edits never silently break the paper's citations or structure.

**Canonical model mandated:** CSL-JSON for every citation; rendering via a real
citeproc/CSL engine, not string templates.

---

## 1. Tech stack — DECIDED

| Layer | Choice | Reasoning |
|---|---|---|
| Backend | **Python (FastAPI)** | Best ecosystem for PDF/citation parsing (GROBID client, citeproc-py) and clean async API client design. |
| Frontend | **React** | Needed for the interactive parse-view / review / approve-edits / export workflow. |
| LLM | **Anthropic Claude API** | Fills narrow, schema-validated steps inside deterministic workflows (§6.0c); strong at structured reasoning over claims and drafting edits. |

Status: **Decided.** Stack confirmed appropriate for the slice.

---

## 1.5 Pipeline stages: Parse / Resolve / Verify — DECIDED

We keep three stages strictly separate. Blurring them was an early mistake; this split is
now canonical.

| Stage | Nature | Job | Network? |
|---|---|---|---|
| **Parse** | Deterministic | PDF → IR: title, abstract, sections, body, reference list, in-text citation **anchors**. "What the paper says about itself." | No |
| **Resolve** | API lookup | Match each reference to a real OpenAlex/S2 record → linkable source + clean CSL-JSON + confidence. | Yes |
| **Verify** | LLM + API | Does the cited source actually support the claim? (Peer review.) | Yes |

**Key principle:** parsing succeeds or fails on its own terms (did we get sections,
metadata, and citations right) — independent of any network call. Resolution and
verification are downstream and do not belong in parsing.

---

## 2. PDF → structure + references (Capability 1)

### Options considered

| Tool | Body text? | Segmented refs + in-text→ref linkage? | Notes |
|---|---|---|---|
| **GROBID** (ML, Java service) | Yes (sections/paras/sentences) | **Yes — with offsets + targets** | Scholarly-specialized; only tool giving the full citation graph. Docker/Java dep. |
| Docling (IBM) | Yes (excellent layout/tables) | No | Best raw structure; would rebuild citation logic ourselves. |
| Marker | Yes (→ Markdown/JSON) | No | RAG-oriented; loses citation semantics. |
| Nougat (Meta) | Yes (great on math) | No | Can hallucinate — unacceptable for "never fabricate". |
| PyMuPDF | Raw text + coords only | No | Lightweight; segmentation would be ad-hoc. |
| CERMINE / science-parse | Yes | Partial | Largely superseded by GROBID. |

### Key finding
GROBID's `processFulltextDocument` returns a TEI document with header (title/abstract/
authors), **body** (sections → paragraphs → sentences), AND a bibliography — plus
**in-text citation markers linked to reference entries with character offsets and
targets**. That citation→reference graph is exactly what Capabilities 2 and 3 depend on.

### Decision — DECIDED
**Primary: GROBID** (full text + structure + references + citation linkage in one pass).
**Fallback: PyMuPDF** — kept in the *design* for raw text/coordinates when GROBID fails,
and used for rendering the original page in the UI. **Build scope:** in this build, a GROBID
failure is surfaced as an explicit parse failure (honest error, per §7.5) rather than a
degraded PyMuPDF parse — the fallback path would yield raw text with no section structure or
citation linkage (a partial IR), so wiring it up is documented as the extension point, not
shipped half-working.

**Reasoning:** GROBID is the only option that gives the in-text→reference linkage we need;
building it on top of a general parser is the "ad-hoc pattern matching" trap the brief
explicitly warns against. We do NOT need a separate body-text extractor. Cost accepted:
running GROBID as a Docker service.

**Hosting — DECIDED:** GROBID runs as a **local Docker service**. Target topology: the whole
app (frontend, backend, GROBID) ships as **one docker-compose** so the entire environment
spins up with a single command — best possible "how to run it" story for the README.

**Image choice — DECIDED:** use the **lightweight CRF-only GROBID image**, not the full
deep-learning image (which is many GB). We only need text structure + reference extraction +
citation linkage — no figure/table models — and CRF is accurate enough for that while keeping
`docker compose up` fast.

---

## 3. Reference string → structured fields (Capability 1, cont.)

### Clarification
citeproc-py (Section 4) is for *rendering* CSL-JSON → styled text — that is the OUTPUT
side, separate from *parsing* reference strings into fields.

### Options considered (parsing side)
GROBID, **AnyStyle**, CERMINE, ParsCit / Neural ParsCit. Research consensus: GROBID and
AnyStyle lead; neither wins universally; they are complementary, not either/or.

### Key insight
Since GROBID (Section 2) already segments AND parses reference fields, **parsing is
largely done by the same pass.** Secondary parsers become *fallbacks* for low-confidence
entries, not a separate primary system.

### Decision — DECIDED
1. **Parse** references via GROBID into structured fields (part of the Parse stage).
2. Reference **resolution** (matching to OpenAlex/S2 for a linkable source + canonical
   CSL-JSON) is **NOT parsing** — it is the Resolve stage (Section 1.5), run downstream.
3. If a reference can't be parsed → **surface as unparseable**, never drop silently.

**Reasoning:** parsing's success criterion is "did we extract the references correctly,"
not "did we find them online." Resolution is valuable but belongs to its own stage so the
parser has no network dependency and can be tested deterministically.

**AnyStyle fallback — DECIDED: defer.** Not included in this build; revisit only if real
failure rates on test papers justify it. (Unparseable entries are already surfaced honestly
via `ParseReport`, so deferring loses no honesty.)

**Resolve timing — DECIDED: eager.** Resolve runs automatically after parse, so downstream
stages (review, edit) always see resolution status without lazy-trigger logic. Upload latency
cost is acceptable and the UI can show resolve progress.

### 3.1 Citation anchor capture — DECIDED
For every in-text citation, the Parse stage records: `reference_id`, its **structural
position** (a `CitationNode` in the block's content — see §6.0b; char offsets are derived on
demand, never stored), and the **context sentence(s)** it sits in. Capture the anchor + context **now** (deterministic,
essentially free since GROBID gives marker offsets). Extract the interpreted **claim** and
verify it **later**, only when the user requests review.

**Reasoning:** anchors are needed regardless — citation-preservation across edits depends
on knowing exactly where each citation is bound. Distilling "the actual claim" is
interpretive LLM work, only needed on demand, so deferring it saves tokens. Principle:
**capture context now, interpret it later.**

### 3.2 LLM-assisted parse validation/repair — DECIDED (conditional)
After GROBID, an **optional validation/repair stage** runs **only on low-confidence items**
(gated by a confidence signal — always-on was considered and rejected on cost/latency).

Hard guardrails:
- It **validates and flags**; it does **not** fabricate. E.g. "ref [12] looks malformed",
  "body cites [23] but no [23] in reference list" — surfacing failures, as the brief rewards.
- For a low-confidence item, send that page's **image + extracted text** to Claude to
  repair structure (mirroring how Claude/ChatGPT read PDFs: text layer + page image +
  vision reasoning). Any repaired citation must still trace to text actually on the page.
- It never adds a reference that isn't in the PDF. LLM's job is "is what we parsed faithful
  to the page?", never "what citations should exist?"

**Why not LLM-only parsing?** Rejected. A single opaque LLM call is the opposite of the
"clear, documented algorithm" the brief weighs highest, and freehand LLM reference reading
risks inventing/normalizing citations (violates non-negotiable #1). Deterministic pipeline
stays the source of truth; LLM is a bounded cross-checker/repairer with provenance.

**Background — how Claude/ChatGPT read PDFs:** hybrid input — extract each page's text
layer AND render each page to an image, then a vision-capable model reasons over both.
Scanned pages fall back to vision OCR. No special parser; that's why born-digital arXiv
PDFs "just work." We borrow the hybrid idea for the repair path only.

### 3.3 Completeness — detecting *missed* citations — DECIDED
Resolution only checks citations we *extracted*; it cannot catch ones the parser missed
(false negatives). We can't prove completeness, so we **detect inconsistencies and surface
them** (→ `ParseReport.suspected_missing`): (1) marker↔reference cross-check (orphans both
ways), (2) reference-count sanity (entries in the detected section vs. parsed), (3)
independent in-text marker scan vs. GROBID's tagged markers, (4) LLM second opinion on the
reference-section page (flag-only, with provenance).

**Reasoning:** completeness is unprovable → report detectable inconsistencies instead of
claiming a clean parse. This is the "surface uncertainty/failures" the brief rewards.

---

## 4. CSL rendering / output — DECIDED

| Concern | Choice | Reasoning |
|---|---|---|
| Render engine | **citeproc-py** + **citeproc-py-styles** | Real CSL processor; ships APA, IEEE, etc. Takes CSL-JSON in, emits styled citations/bibliography. Satisfies the "use CSL, not templates" mandate. |
| Style detection | Auto-detect if possible, else **user picks** | Exactly the fallback the brief allows. |

Status: **Decided.** CSL-JSON is the single canonical citation model end-to-end.

### 4.1 Rendering the paper & showing diffs — DECIDED
Clarification: **only citations are CSL; the body is plain structured text in the IR.** CSL
is not a document format. So the paper view is assembled, not stored pre-rendered:
- **Body** → HTML from IR sections/blocks (frontend).
- **In-text markers + bibliography** → citeproc-py (CSL-JSON + `.csl` → HTML), injected at
  anchor spans.
- These combine into a **view model** the React UI renders.
- **Diffs:** build the view model before/after a proposed op, diff prose + citation set, show
  inline; on approval apply op to IR and re-render affected sections. IR = single source of
  truth, no separate rendered copy to sync.

**Reasoning:** keeps the IR canonical and rendering derived; numbering/labels always come
from CSL (see §6.1), and diffs are computed from the same render path the user sees.

---

## 5. External academic search (Capability 2 + resolution) — DECIDED

**Scope locked to the two APIs named in the brief: OpenAlex + Semantic Scholar.**
(Crossref considered earlier; dropped to stay within the brief's boundary.)

| API | Role | Notes (verified 2026-06-10) |
|---|---|---|
| **OpenAlex** | Primary | **Free API key now required** (policy changed Feb 2026 — the old no-key/polite-pool model is gone). Free tier = $1/day usage credit, costs vary per operation. (The brief says "OpenAlex needs no key" — true when it was written; changed since. Note this in the README.) Abstracts come as an **inverted index** — must reconstruct to plaintext. |
| **Semantic Scholar** | Secondary | Free key → **1 req/s dedicated**. Unauthenticated = shared pool, throttled under load — unreliable; use a key. Often better abstract coverage. |

**Rate limiting — DECIDED:** limits are per-second (S2) / per-day-budget (OpenAlex), so the
client gets both defenses: (1) **client-side throttling** (token bucket per API, 1 req/s for
S2) with retry/backoff on 429s; (2) the **WorkCache** (§5.1) absorbs repeat lookups, so dev
iterations and re-reviews don't burn quota. Both API keys live in `.env` (see
`SYSTEM_DESIGN.md` §6.2).

**Two distinct uses of these APIs (kept separate in design — see stages, Section 1.5):**
1. **Resolve** — match references to real records (downstream of parsing, not inside it).
2. **Verify** (peer review) — fetch a cited work's abstract, check the claim is supported.

**Decision:** Clean client interface behind an internal abstraction, with **caching** so
repeated lookups are cheap and rate limits don't bite. Calls stay honest (live/cached/
recorded all acceptable per brief).

### 5.1 Cross-document caching — DECIDED ("hot papers")
The IR is per-document, but the same work recurs across many papers — so we add a **global,
cross-document cache** to avoid re-resolving / re-fetching. Two tables with different reuse
rules:

- **WorkCache** — keyed by canonical external id (DOI / OpenAlex id): resolved CSL-JSON +
  reconstructed abstract + source/url. **Fully reusable across papers** (a work is a work).
- **ClaimVerificationCache** — keyed by **(claim_fingerprint, external_id)**: the verdict
  (supported/unsupported/uncertain/unverifiable) + evidence. **Reusable only for the same
  claim against the same work.** (`unverifiable` is cached too, with `checked_at` — abstract
  availability can change, so it can be re-checked later.)

**Reasoning:** metadata + abstract depend only on the work → cache aggressively, big API
savings on popular papers. **Verification is claim-specific** — the same source supports
claim A but not claim B — so a verdict is valid only for the (claim, work) pair, never the
work alone. This makes re-review after edits and revisiting hot papers cheap, without ever
reusing a verdict out of its real context. `Reference.resolution` points into WorkCache.

Status: **Decided.**

### 5.2 Search honesty — no keyword-search dressed as semantic — DECIDED (Gap #1)
The brief explicitly warns against "a keyword search dressed up as semantic search." So we
**state what each search actually is** and label findings by the real method used:
- **OpenAlex** — relevance/keyword ranking over its index.
- **Semantic Scholar** — relevance search, plus optional embedding-based relevance
  (SPECTER) where used.

`search_external` results carry a `method` tag (e.g. `keyword`, `relevance`, `embedding`) so
the UI never implies semantic matching we didn't perform. If we only did keyword matching, we
say keyword. **Reasoning:** honesty is a non-negotiable; mislabeling search quality is the
exact failure the brief calls out.

### 6.0a Verification is abstract-limited — DECIDED (Gap #2)
`verify_claim` checks the claim against the cited work's **abstract**, not full text — and
OpenAlex lacks abstracts for a large fraction of works. Verdict states are therefore:
`supported | unsupported | uncertain | unverifiable`, where **`unverifiable` = no abstract
available or abstract insufficient to judge**. We never emit a confident verdict we can't
support. **Reasoning:** abstract-only evidence is a real limitation; surfacing "couldn't
verify" is honest, a false verdict is not. (Full-text retrieval is a future enhancement.)

---

## 6. The agent — peer review + NL editing (Capabilities 2 & 3) — DECIDED

> Most heavily-weighted piece. Full tool catalog, operation/data types, workflow, and
> walkthroughs are in `SYSTEM_DESIGN.md` §4.1–4.4 (Diagram 2). Key decisions + reasoning below.

**Pattern — REVISED 2026-06-10: deterministic workflow, not an autonomous agent loop.**
Control flow lives in **code** (routing + fixed per-intent pipelines); Claude fills
**narrow, schema-validated steps** inside it. Explicitly NOT one giant prompt — and NOT a
free tool-calling loop either. Tradeoff analysis in §6.0c below.

**Two-layer split (the core decision — survives the revision unchanged):**
- **LLM steps (Claude):** classify intent, extract claims, judge relevance, verify claims,
  draft replacement text — each a narrow call with a typed input/output contract.
- **Workflow + tool layer (deterministic code):** owns sequencing/branching/retries;
  retrieval (OpenAlex/S2), CSL rendering, building/applying structured edits to the IR,
  validation. Does the work, testably.

**Reasoning:** Claude **never** mutates the IR directly or writes a source; it proposes typed
operations the tool layer validates and applies, and sources only ever come from API tools.
This is how we keep "no giant prompt," honest sources, and testable behavior simultaneously.

**Command → actions:** classify intent + scope (**one routing LLM call**) → code dispatches
to the **fixed pipeline for that intent** → run steps → (edits) guard with
`validate_citations`, bounced violations retried by code (bounded, ≤N, then surfaced
honestly) → present findings/diff → apply transactionally on approval.

**Citation preservation (non-negotiable #2) — enforced structurally, not by trust:**
- Citations live as **stable IDs anchored structurally** — `CitationNode`s in block content
  (§6.0b), not char offsets.
- Edits operate on the IR, not raw text.
- Text-changing ops must return an **anchor_map** (each existing citation → its position in
  the rewritten node sequence, or "claim removed"); the LLM proposes a *mapping*, not a free
  rewrite of stored text.
- A deterministic **validation pass diffs the citation set before/after** every edit — any
  drop/detachment bounces back to the workflow's revision step (coded, bounded retry — §6.0c),
  never applied silently. This is why the anchor_map matters: it lets the guard mechanically
  catch violations.

### 6.0 Finding type: uncited claims — DECIDED (placeholder; detail in agent schema)
The brief's "missing work… searched by claim" requires detecting claims **in the prose that
have no citation but should** — distinct from verifying existing citations and from parsing
completeness. Belongs in the peer-review/agent layer as a finding type (working name
`flag_uncited_claims`):
1. **Detect** citation-worthy uncited claims — Claude scans the body; the IR's anchors tell us
   which sentences have no citation. Flag empirical results, prior-work attributions,
   quantitative/"well established" claims; do **not** flag the authors' own contributions,
   transitions, or definitions. Precision-sensitive → human-in-the-loop suggestions, never
   auto-edits.
2. **Ground** each flag via `search_external` (OpenAlex/S2) → a real, linkable candidate; if
   none is solid, say so honestly, never invent (non-negotiable #1).
3. **Shared machinery** with editing: review *surfaces* the gap, the "add citations to X"
   edit *fills* it with an approved real source.

Two sub-types under "missing work": **claim-level** (this sentence needs a citation) and
**topic/section-level** (a whole related-work area is missing). Both via `search_external`.
**Status:** realized in the schema — `extract_claims` returns `has_citation`, and an uncited
citation-worthy claim becomes a `Finding{type: uncited_claim}` grounded by `search_external`
(`SYSTEM_DESIGN.md` §4.1–4.4).

### 6.0b Block representation: inline nodes, not offset spans — DECIDED
Two distinct lists in the IR, never conflated:
- **`references[]` (CSL-JSON)** = *what* is cited — bibliography, one per unique work, **no
  location**.
- **`citations[]` (anchors)** = *where* a marker appears — one per occurrence, tied to a block.
The **span/position lives in the anchor, never in the CSL list.**

A block's content is stored as **ordered inline nodes** (`TextRun` | `CitationNode`), **not**
a flat string + char offsets. A citation is a node positioned structurally between text runs.

**Reasoning:** the product is an editor doing frequent inserts/rewrites. With char-offset
spans, every mid-block insert/delete forces shifting the offsets of all later anchors
(brittle across many edits). With inline nodes, insert/delete = **splice nodes** → citation
positions stay correct with no offset arithmetic, and "citations survive edits" becomes
almost free. Char offsets are derived on demand if any tool needs them. (Standard rich-text
document-model approach — ProseMirror/Slate.) See `SYSTEM_DESIGN.md` §2 and §4.4.

### 6.0c Control flow: deterministic workflow vs. agent loop — DECIDED (revised)

Prompted by interviewer guidance; matches Anthropic's "Building Effective Agents": prefer
**workflows** (code owns control flow, LLM fills steps) over **agents** (model owns control
flow), escalating only when the path can't be enumerated.

**Decision rule: can we draw the flowchart in advance?** For every flow in this product —
yes:

| Flow | Shape | Pattern |
|---|---|---|
| Peer review | `extract_claims` → per claim: cited → `fetch_work`+`verify_claim`; uncited → `search_external`+`assess_relevance` | coded **map over claims** (parallelizable) |
| NL editing | small known command space (add citations / shorten / insert / find support) | **routing**: 1 LLM call → {intent, scope} → fixed per-intent pipeline |
| Guard violation | revise the failed op | **coded bounded retry** (≤N, then surface honestly) — not agent self-direction |
| Empty search | try a different query | coded retry with an LLM "reformulate query" step, bounded |

**Why workflow wins here:**
- **Testability (the brief's top criterion):** same input → same path; each LLM step has a
  typed contract, unit-testable against recorded fixtures. Agent trajectories differ per
  run → regression testing is genuinely hard.
- **Reliability compounds correctly:** a 30-claim review ≈ 60+ decisions; at 95%
  per-decision reliability an agent trajectory succeeds rarely, while per-step validated
  calls fail independently and retry cheaply.
- **Bounded cost/latency:** N calls with minimal prompts, per-claim calls parallelizable;
  an agent loop re-sends growing context every iteration.
- **Non-negotiables:** sources-from-APIs-only and the citation guard are easier to enforce
  structurally when the model never owns control flow.

**What survives from the agent framing:** "agentic editing" is the **UX** (NL command →
actions → approve); internally it's routing + prompt chaining. The two-layer split, tool
catalog, guard, and anchor_map are unchanged — the orchestrator simply stops being a Claude
tool-calling loop and becomes ordinary code.

**Revisit if:** commands become genuinely open-ended ("improve the whole paper however you
see fit") — then escalate *that entry point only* to an orchestrator-workers pattern, keeping
everything else as boring, testable pipeline.

### 6.1 Numbering & sequence on insert — DECIDED (solved by CSL)
Inserting a citation mid-paper never desyncs "[12], [13]…" because **we never store or
manipulate numbers.** The IR holds stable citation IDs + CSL-JSON references; the literal
labels are a *rendering output* recomputed by citeproc over the final ordered set at
render/export. Insert = add a `Reference` + an `InTextCitation` anchor with a stable ID;
numeric or author-year labels re-derive automatically.

**Reasoning:** this is precisely why the brief mandates CSL — renumbering becomes a
non-problem, and we avoid the classic bug of manual renumbering after an insert.

### 6.2 Undo / change history — DECIDED (designed-for, scoped out)
Edits are **operations on the IR**, hence naturally replayable/reversible. An undo/change-
history stack (keep the ordered op list; reverse or replay) falls out of the model cheaply.

**Status:** product requirement we designed for, **not implemented in this build**
(out of assessment scope). Recorded to show the architecture already supports it.

**Export — DECIDED: LaTeX rebuild**, as the brief recommends — structure, sections, and
bibliography (via CSL) survive the round trip. Text + citations only (figures/tables/
equations out of scope, §7.6 — the export states this explicitly).

**Export bibliography scope — DECIDED 2026-06-10:** the exported bibliography includes
**every** reference parsed from the paper, cited or not — nothing the source PDF had is
silently dropped. (The in-app rendered view remains cited-only per CSL semantics; uncited
entries are flagged via `ParseReport` warnings.)

Status: **Decided — detailed design in `SYSTEM_DESIGN.md` §4 (tool catalog, workflow,
walkthroughs).**

---

## 7. Intermediate representation (IR) — TO DESIGN

**IR = Intermediate Representation** — the structured data model the pipeline produces and
passes between stages, so nothing downstream touches raw PDF or raw text. It is the backbone
connecting parse → resolve → review → edit → export. Needs to hold:
- document structure (title, abstract, metadata, sections → paragraphs/sentences),
- in-text citation **anchors**: stable `reference_id` + structural position (`CitationNode`,
  §6.0b) + **context sentence(s)** captured at parse time (Section 3.1),
- the reference list as **CSL-JSON**, plus resolution status + source link (filled by the
  Resolve stage, empty after Parse alone),
- per-item confidence / unparseable / unresolved flags (for honest failure surfacing).

The IR is **per-document**; the cross-document `WorkCache` / `ClaimVerificationCache`
(Section 5.1) is a separate global scope. See `SYSTEM_DESIGN.md` §2 for the full schema.

**Storage shape — DECIDED:** the entire IR (whole-paper model) is serialized as **one JSON
object** in a single JSONB column, **one row per paper/session**. The CSL-JSON references are
the `references[]` list **nested inside** that IR JSON — not a separate store. The cross-
document caches (`WorkCache`, `ClaimVerificationCache`) are **separate tables** keyed by
external id; an IR reference points into `WorkCache` by `external_id`, so canonical metadata
+ abstract live **once** in `WorkCache` and are not duplicated per paper.

**Engine — DECIDED:**
- **Production: Postgres + JSONB** as system of record; **Redis** in front of the hot caches
  when they grow; **S3** (object storage) for large immutable artifacts (original PDF,
  rendered snapshots).
- **Dev/demo: SQLite** on the same SQL+JSON model — a faithful swap-in stand-in (Postgres
  migration is ~a connection-string change, not a rewrite). Choosing SQLite for the build
  therefore *de-risks* the Postgres production choice rather than being an unrelated shortcut.

**Why Postgres+JSONB and NOT a document DB — reasoning follows the access pattern, not the
"nested" shape of the data:**
- The IR is **blob-by-id**: loaded whole, mutated in app memory, saved whole. We never query
  *into* its nested arrays at the DB level. The caches are **KV point lookups**. So a document
  DB's signature strength (rich nested querying) is mostly unused by us.
- **Transactional edits:** applying an edit = mutate IR + append undo history (+ cache write)
  in **one atomic commit** → no half-applied edits. Directly serves non-negotiable #2 ("never
  silently break the paper").
- **One engine covers both shapes:** IR as JSONB, caches as indexed relational tables.

**Options considered:**

| Option | Why not chosen as primary |
|---|---|
| **Postgres + JSONB** | **CHOSEN.** Handles blob IR + indexed caches in one engine; ACID transactions for atomic edits; ubiquitous, low-ops. |
| MongoDB | Native document fit, but its strengths (nested query, flexible schema) are ones we barely use, and historically weaker cross-document transactions work against our atomic-edit need. |
| DynamoDB | Great for the KV caches at scale, but the **400 KB item limit** can't hold a full paper IR (would need S3 + pointer), limited cross-item transactions, AWS lock-in. Overkill for our scale. |
| Redis-only / pure KV | No durable system-of-record or transactions for the IR. Ideal as a *cache layer*, not the primary store. |

**Revisit if:** heavy cross-paper analytics emerge (e.g. "across all papers, find every claim
citing work X") or the IR becomes genuinely free-form per document → then reconsider a
document DB.

Status: **Decided** (detailed schema in next phase).

---

## 7.5 Cross-cutting: surfacing uncertainty & failures — DECIDED (Gap #3)

The brief makes honesty a non-negotiable ("a fabricated citation… is worse than an honest
limitation you can see"). We consolidate every uncertain/empty/low-confidence outcome into a
single principle: **nothing uncertain is hidden; it is surfaced to the user.** The cases and
where each is represented:

| Situation | Surfaced as |
|---|---|
| Citation extracted but not structurable | `ParseReport.unparseable_refs` |
| Citation likely missed entirely | `ParseReport.suspected_missing` (§3.3) |
| Reference can't be matched to a real record | `Resolution.status = unresolved` |
| Match found but weak | `Resolution.match_confidence` (low → flagged) |
| Search returns nothing | explicit "no source found" finding — never invent one |
| Claim can't be checked (no/insufficient abstract) | verdict `unverifiable` (§6.0a) |
| Search method weaker than implied | `method` tag on results (§5.2) |

**Reasoning:** a single explicit honesty contract is easier to test and review than honesty
scattered per-feature, and it directly backs non-negotiable #1.

---

## 7.6 Scope: text-only; figures/tables/equations out of scope — DECIDED (Gap #4)

**Current design scope:** the pipeline, agent, and export operate on **text and citations
only.** Figures, tables, and equations are **out of scope** for this build.

**Stated limitation (surfaced honestly):** a paper rebuilt from the IR will **not** include
its figures, tables, or equations. **Inline math** inside body paragraphs comes through
GROBID's text extraction as plain unicode and may render imperfectly in the LaTeX export —
stated as a known limitation, not silently mangled. We say so plainly in the UI/README rather than emitting a
silently incomplete document — consistent with §7.5.

**How we *would* do it honestly (future work, not built):**
- **Figures & tables:** [pdffigures2](https://github.com/allenai/pdffigures2) extracts each
  region + caption + label + bbox; crop to an image and store as an **opaque IR block**
  (immutable, pass-through), re-embed on export via `\includegraphics`. Preserve, don't
  reconstruct.
- **Display equations:** crop-as-image (faithful, no hallucination risk).
- **Inline math / equation→LaTeX OCR:** texify / pix2tex / Pix2Text / Mathpix exist but
  **hallucinate** — would require confidence scoring + flagging low-confidence conversions,
  never trusting a silent (possibly wrong) result.
- **Cross-references** ("see Figure 2") stay valid because these elements are never reordered
  or renumbered.

**Reasoning:** extracting figures/equations *correctly and honestly* is real work with real
accuracy risk (esp. equation OCR). For a 48h slice that grades depth on text+citations, the
honest move is to scope it out and **say so**, not ship a half-working reconstruction. The
"opaque preserved block" design above is the clean extension path when we pick it up.

---

## 8. Open decisions to resolve (rolling list)

- [ ] Confidence signal to gate the conditional LLM validation stage (Section 3.2) — what
      from GROBID drives "low-confidence"? (parse confidence scores, ref/marker mismatch, etc.)
      *Empirical — settle during implementation against real GROBID output.*

### Resolved
- [x] GROBID hosting: **local Docker**; target = one docker-compose for frontend + backend +
      GROBID so the whole env spins up with a single command (Section 2).
- [x] AnyStyle fallback parser: **defer** — unparseables are surfaced via ParseReport;
      revisit on real failure rates (Section 3).
- [x] Reference resolution timing: **eager** after parse (Section 3).
- [x] Export: **full LaTeX rebuild**, per the brief's recommendation (Section 6.2).
- [x] API usage mode for the demo: **live calls through the caching client** (Section 5) —
      live + cached, both honest per the brief.
- [x] PyMuPDF fallback: kept in the design; **this build surfaces GROBID failure as an
      explicit parse failure** and documents the fallback as the extension point (Section 2).
- [x] Control flow: **deterministic workflows** (routing + per-intent pipelines + coded
      bounded retries) with Claude in narrow schema-validated steps — not an autonomous
      agent loop (Section 6.0c).
- [x] Resolution belongs to its own stage, not parsing (Section 1.5).
- [x] Capture citation anchor + context at parse time; interpret claim later (Section 3.1).
- [x] LLM parse validation/repair: conditional (low-confidence only), flag-or-repair-with-
      provenance, never fabricate (Section 3.2).
- [x] Completeness: detect & surface missed citations via cross-checks, don't claim a clean
      parse (Section 3.3).
- [x] Rendering: body is plain text in IR, citations via citeproc; view model assembled, not
      stored; diffs from the same render path (Section 4.1).
- [x] Cross-document caching: WorkCache (reuse by work) vs. ClaimVerificationCache (reuse by
      claim+work) (Section 5.1).
- [x] IR store: **Postgres + JSONB** primary (prod) + Redis caches + S3 artifacts; SQLite as
      faithful dev stand-in. Chosen over Mongo/DynamoDB on access-pattern + transactional-edit
      grounds, not on "nested" shape (Section 7).

---

## 9. Phased roadmap

1. **Info gathering & decisions** — (in progress) lock library/architecture choices.
2. **High-level design** — define canonical CSL-JSON model + IR; draw the two required
   system-design diagrams (citation pipeline; agent).
3. **Component design** — module boundaries: PDF parser, citation parser/normalizer,
   external-search client, agent/tools, edit engine, exporter, API, UI.
4. **Implementation (vertical slice first)** — parse → review → edit → export on one real
   arXiv paper; then harden multi-style + failure surfacing.
5. **Testing & writeup** — real tests on core (parsing, CSL round-trip, citation
   preservation); README + design doc + screen recording + AI-use note + limitations.

---

## Appendix: key sources

- GROBID full-text/TEI output — https://grobid.readthedocs.io/en/latest/TEI-encoding-of-results/
- GROBID REST API — https://grobid.readthedocs.io/en/latest/Grobid-service/
- PDF parsing comparative study — https://arxiv.org/abs/2410.09871
- Docling/Unstructured/LlamaParse benchmark — https://procycons.com/en/blogs/pdf-data-extraction-benchmark/
- Reference parser evaluation — https://arxiv.org/abs/2004.10410
- Neural ParsCit — https://link.springer.com/article/10.1007/s00799-018-0242-1
- citeproc-py — https://github.com/citeproc-py/citeproc-py
- citeproc-py-styles — https://pypi.org/project/citeproc-py-styles/
- OpenAlex rate limits — https://github.com/ourresearch/openalex-docs/blob/main/how-to-use-the-api/rate-limits-and-authentication.md
- OpenAlex work object / abstracts — https://docs.openalex.org/api-entities/works/work-object
- Anthropic multi-agent system — https://www.anthropic.com/engineering/multi-agent-research-system

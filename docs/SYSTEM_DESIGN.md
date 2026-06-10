# Paper Improvement Agent — High-Level System Design

> Companion to `DESIGN_DECISIONS.md`. This is the architecture: the canonical data model,
> the two pipelines the brief asks us to design (citation parsing; the agent), and the
> module boundaries. Implementation-specific planning is handed off to Claude Code.
>
> Last updated: 2026-06-10

> **The brief asks for two system-design writeups. Map to this doc:**
> - **Piece 1 — Citation parsing** (pipeline steps · intermediate representation · where
>   CSL-JSON fits · styles · failures): §2 (IR) + §3 (Diagram 1, completeness, styles).
> - **Piece 2 — The agent** (command → actions · plan/run operations · calling OpenAlex/S2 ·
>   keeping citations intact): §4 (Diagram 2 + tool catalog, workflow, walkthroughs).

---

## 1. Architecture at a glance

```mermaid
flowchart LR
    UI[React UI<br/>upload · parse view · review · approve · export]
    API[FastAPI backend]
    PARSE[Parse pipeline]
    AGENT[Agent: review + edit]
    STORE[(IR store)]
    EXT[OpenAlex / Semantic Scholar<br/>client + cache]
    CSL[citeproc-py<br/>CSL render/export]

    UI <--> API
    API --> PARSE --> STORE
    API --> AGENT
    AGENT <--> STORE
    AGENT --> EXT
    PARSE -. resolve stage .-> EXT
    AGENT --> CSL
    API --> CSL
```

Everything downstream of parsing reads/writes the **IR** (Intermediate Representation),
never raw PDF or raw text. The IR is the contract between every component.

---

## 2. Canonical data model (the IR - Intermediate Representation)

One model flows through all stages. **References are CSL-JSON** (the mandated canonical
citation model); the IR wraps the whole paper around them. Stable IDs are what make the
non-negotiables enforceable: every in-text citation is anchored both to a **reference** and
to a **text span**.

> **Clarification:** only citations/references are CSL-JSON. The **body** (sections →
> paragraphs → sentences) is plain structured text in the IR. CSL is *not* a document
> format — it never holds the paper's prose. This matters for rendering (Section 4.5).

**Two lists, two jobs — do not conflate them:**
- **`references[]` (CSL-JSON) = *what* is cited.** The bibliography; one entry per unique
  work; **no location** (CSL has no concept of position in the paper). ≈ the "Works Cited" page.
- **`citations[]` (anchors) = *where* each marker appears.** Tied to a block; one per
  *occurrence* (a work cited 5× → **1** reference, **5** anchors). ≈ the "[12]" marks in the text.

The **span/position lives in the anchor (`citations[]`), never in the CSL list.** citeproc
joins them at render: CSL list (what) + ordered anchors (where) → the numbers.

```
Document
  metadata: { title, authors[], abstract, doi?, detected_style?, source_filename }
  sections:   Section[]
  references: Reference[]        # canonical = CSL-JSON, one per bibliography entry
  citations:  InTextCitation[]   # anchors linking body text -> references
  parse_report: ParseReport      # honest failure surfacing

Section
  id            # stable, e.g. "sec-3"
  heading
  level
  blocks: Block[]

Block                            # a paragraph (or list item, caption, ...)
  id            # stable, e.g. "sec-3/p-2"
  kind          # paragraph | caption | list_item | ...
  content: InlineNode[]          # ORDERED inline nodes — NOT a flat string

InlineNode  =  TextRun     { text }
            |  CitationNode { citation_id }   # a citation marker, positioned structurally
  # Citations are NODES in the content sequence, not char offsets. Insert/delete = splice
  # nodes, so positions stay correct with NO offset arithmetic. Char offsets, if some tool
  # needs them, are DERIVED on demand by walking the nodes.

InTextCitation                   # an anchor (registry entry) — captured at PARSE time (Decision 3.1)
  id            # stable, e.g. "cit-12"  (referenced by a CitationNode in some block.content)
  reference_ids: string[]        # which Reference(s) this marker points to  (-> references[])
  block_id                       # the block whose content holds this citation's node
  context_sentence               # the sentence it sits in (for later claim verification)
  # POSITION is structural — the CitationNode's place in block.content — NOT stored as
  # offsets here. The *interpreted claim* is NOT stored; it is derived later, on review.

Reference
  id            # stable, e.g. "ref-12"
  raw_string                     # exactly as parsed from the PDF
  csl: CSL-JSON                  # canonical structured form (may be partial after parse)
  parse_confidence: float
  parse_status                   # parsed | unparseable
  resolution: Resolution         # filled by RESOLVE stage; empty after parse alone

Resolution
  status        # pending | resolved | unresolved
  source        # openalex | semantic_scholar | null
  matched_id    # external work id
  url           # real, linkable source
  match_confidence: float

ParseReport
  overall_confidence: float
  warnings: string[]             # e.g. "body cites [23] but no [23] in reference list"
  unparseable_refs: string[]     # extracted but couldn't structure — surfaced, never dropped
  suspected_missing: string[]    # likely NOT extracted at all (completeness, Section 3.1)
  low_confidence_items: string[] # gates the conditional LLM validation stage (3.2)
```

**Invariants the rest of the system can rely on:**
1. Every `InTextCitation.reference_ids` resolves to a real `Reference.id`, or is flagged.
2. Every `Reference` is CSL-JSON; rendering/formatting always goes through citeproc-py.
3. Citation position is **structural** (a `CitationNode` in `block.content`) — so edits
   splice nodes and the validator can detect any drop/detachment.
4. Anything unparseable/unresolved appears in `ParseReport` — never silently removed.

### 2.1 Two scopes: per-document IR vs. global cache

The IR above is **per-document**. We add a **global, cross-document cache** so the same
work isn't re-resolved or re-fetched for every paper (your "hot papers" point). Two tables:

```
WorkCache                         # keyed by canonical external id (DOI / OpenAlex id)
  external_id
  csl: CSL-JSON                   # resolved metadata
  abstract                        # reconstructed plaintext (OpenAlex inverted index / S2)
  source, url, fetched_at
  # FULLY reusable across papers — the same work is the same work.

ClaimVerificationCache            # keyed by (claim_fingerprint, external_id)
  claim_fingerprint               # normalized/hashed claim text
  external_id
  verdict                         # supported | unsupported | uncertain | unverifiable
  evidence, model, checked_at
  # Reusable when the SAME claim is checked against the SAME work.
  # `unverifiable` (no/insufficient abstract) is cached too — checked_at allows a later
  # re-check, since abstract availability can change.
```

**Why the split:** metadata + abstract depend only on the work, so they cache aggressively
and cut API calls dramatically. **Verification is claim-specific** — the same source can
support claim A but not claim B — so a verdict is only valid for a (claim, work) *pair*,
not for the work alone. This makes re-running review after edits, and revisiting popular
papers, cheap, without ever reusing a verdict in a context where it wasn't actually checked.

A `Reference.resolution` simply points into `WorkCache` by `external_id`.

---

## 3. Diagram 1 — Citation parsing pipeline

How the PDF becomes parsable, normalized citations. (Parse stage = deterministic; Resolve
is shown adjacent but is a separate stage — see `DESIGN_DECISIONS.md` §1.5.)

```mermaid
flowchart TD
    PDF[Upload paper.pdf]
    GROBID["GROBID processFulltextDocument<br/>ML, scholarly-specialized"]
    FALLBACK["PyMuPDF fallback<br/>raw text + coords"]
    TEI["TEI XML: header, body sections/paras,<br/>bibliography, in-text markers with offsets"]
    MAP["TEI to IR mapper"]
    IR0["IR draft: structure + raw refs + citation anchors"]
    CONF{"Low-confidence items?"}
    LLM["LLM validate/repair, conditional<br/>page image + text to Claude<br/>flag or repair with provenance, never fabricate"]
    NORM["Reference field normalization to CSL-JSON"]
    REPORT["ParseReport: warnings,<br/>unparseable, low-confidence"]
    IR1[("IR: parsed")]
    RESOLVE["RESOLVE stage, separate<br/>match each ref to OpenAlex/S2<br/>fills link + canonical CSL-JSON + confidence"]

    PDF --> GROBID
    GROBID -->|success| TEI
    GROBID -->|failure| FALLBACK
    FALLBACK --> MAP
    TEI --> MAP
    MAP --> IR0
    IR0 --> CONF
    CONF -->|yes| LLM
    LLM --> NORM
    CONF -->|no| NORM
    NORM --> IR1
    IR0 --> REPORT
    REPORT --> IR1
    IR1 -.-> RESOLVE
    RESOLVE -.-> IR1
```

Key points:
- GROBID gives **body text + structure + references + in-text→reference linkage** in one
  pass — we do not build segmentation by hand (avoids the "ad-hoc" trap).
- **Fallback path is designed, not shipped:** PyMuPDF yields raw text only — no section
  structure or citation linkage — so it would produce a *partial* IR at best. In this build a
  GROBID failure is surfaced as an **explicit parse failure** (honest error per the brief);
  the PyMuPDF branch in the diagram is the documented extension point. PyMuPDF is still used
  to render original pages in the UI and page images for the LLM repair stage.
- The **TEI→IR mapper** is where TEI's imperfect mapping to CSL-JSON is handled explicitly.
- **LLM repair is bounded**: low-confidence only, flag-or-repair-with-provenance, never
  invents a reference (protects non-negotiable #1).
- **Failures are first-class**: `ParseReport` surfaces them to the UI.

### 3.1 Completeness — detecting *missed* citations

Resolution only checks citations we *extracted*; it can't catch ones the parser missed
entirely (false negatives). We can't prove completeness, so we **detect inconsistencies and
surface them** (→ `ParseReport.suspected_missing` / `warnings`):

1. **Marker ↔ reference cross-check** — every in-text marker should map to a reference
   entry, and ideally every entry is cited at least once; flag orphans both ways.
2. **Reference-count sanity** — heuristically count entries in the detected reference
   *section* and compare to the number actually parsed; a shortfall = likely misses.
3. **Independent marker scan** — scan body text for citation-marker patterns (`[n]`,
   author-year) independently of GROBID; pattern hits GROBID didn't tag = suspected missed
   in-text citations.
4. **LLM second opinion** (conditional stage 3.2) — ask Claude whether the reference-section
   page image shows entries not in the parsed list; flag only, with provenance, never fabricate.

**Principle:** completeness is unprovable → report detectable inconsistencies instead of
claiming a clean parse.

### 3.2 Handling multiple citation styles

Real papers use APA, IEEE, numbered, author-year, etc. We handle this in two places, neither
of which is style-specific regex:

- **Parsing is style-agnostic.** GROBID's ML reference model segments and parses references
  regardless of style; the **TEI→IR mapper normalizes every entry into CSL-JSON**, so the
  rest of the system never sees raw style differences. Resolution against OpenAlex/S2 further
  canonicalizes the metadata.
- **Rendering is style-driven by CSL.** The output style (APA/IEEE/…) comes from a `.csl`
  file via citeproc — **detected** from the parsed paper where possible, otherwise the
  **user picks** it. In-text marker *shape* (`[12]` vs `(Smith, 2020)`) is therefore a
  rendering concern, not stored state.

So the same CSL-JSON model carries any input style in and renders any target style out.

---

## 4. Diagram 2 — The agent (peer review + NL editing)

How a command turns into actions, how we plan/run operations, how we call the APIs, and how
citations stay intact. **Control flow is deterministic code** — a router + fixed per-intent
pipelines (Anthropic's "workflows over agents" guidance; see `DESIGN_DECISIONS.md` §6.0c).
Claude fills **narrow, schema-validated steps**; every **source** is a real API hit; every
**edit** passes a citation-preservation check before the user ever sees it.

```mermaid
flowchart TD
    CMD[User: NL command or 'review']
    ORCH["Workflow engine (deterministic code)<br/>classify_intent: 1 Claude call -> {intent, scope}<br/>then the fixed pipeline for that intent"]
    subgraph TOOLS[Deterministic tools]
      SEARCH[search_external<br/>OpenAlex / S2]
      ABS[fetch_abstract]
      VERIFY[verify_claim]
      EDIT[edit ops:<br/>add_citation · shorten_section · ...]
      REND[csl_render<br/>citeproc-py]
    end
    PROPOSE[Proposed change set<br/>+ findings, each linked to a real source]
    GUARD{Citation-preservation<br/>validator:<br/>diff citation set before/after}
    APPROVE[User reviews & approves]
    APPLY[Apply ops to IR]
    EXPORT[Export: rebuild LaTeX<br/>+ bibliography via CSL]

    CMD --> ORCH
    ORCH <--> TOOLS
    TOOLS --> PROPOSE --> GUARD
    GUARD -- ok --> APPROVE --> APPLY --> EXPORT
    GUARD -- violation --> ORCH
    APPLY -.-> IR[(IR store)]
    ORCH <-.-> IR
```

Two flows share this machinery:

- **Peer review:** pipeline = {extract claims from sections, flag uncited claims, `search_external`
  for missing work, `fetch_abstract` + `verify_claim` for existing citations}. Output =
  reviewer-style findings, each grounded in a real, linkable source. No source = no finding
  (never hallucinate). `verify_claim` works from the **abstract only**, so verdicts are
  `supported | unsupported | uncertain | unverifiable` (no/insufficient abstract). Search
  results carry a **`method`** tag (`keyword | relevance | embedding`) — no keyword search
  dressed up as semantic.
- **NL editing:** pipeline output = typed edit operations over the IR. New claims must carry a real
  citation (via `search_external`). Every proposed change is diffed by the
  **citation-preservation validator** before approval.

> **Cross-cutting honesty contract:** every uncertain/empty/low-confidence outcome is
> surfaced, never hidden — unparseable, suspected-missing, unresolved, low-confidence match,
> empty search, `unverifiable` claim, weaker-than-implied search method. See
> `DESIGN_DECISIONS.md` §7.5.

**Why not one giant prompt — and why not an autonomous agent loop:** code owns sequencing,
branching, and retries; Claude calls are narrow steps with typed contracts, and deterministic
tools do retrieval, rendering, and the structural edit/validation. Same input → same path:
each step is unit-testable against recorded fixtures, cost/latency are bounded (N calls, no
growing-context loop), per-claim work parallelizes, and trajectory-level failure compounding
is avoided. A `GUARD` violation triggers a **coded, bounded retry** (≤N, then surfaced
honestly) — not agent self-direction. Full tradeoff: `DESIGN_DECISIONS.md` §6.0c.

### 4.1 Two layers, and the tool catalog

The system is split so the non-deterministic part can never compromise the non-negotiables:

- **LLM steps (Claude):** classify intent, extract claims, judge relevance, verify claims,
  draft replacement text — each a **narrow call with a typed input/output contract**,
  invoked by the workflow code. Claude never chooses what runs next.
- **Workflow + tool layer (deterministic code):** owns all sequencing/branching/retries;
  retrieval, CSL rendering, building/applying structured edits to the IR, and validation.
  Does the work, predictably and testably.

Claude **never** mutates the IR directly or writes a source — it proposes typed operations
that the tool layer validates and applies. Sources only ever come from API tools. (The
"Claude reasoning" rows below are schema-validated LLM steps called by the workflow — not
autonomous tool choices.)

| Tool | Layer | Contract (in → out) |
|---|---|---|
| `search_external(query, filters?)` | deterministic (API) | → `Work[]` `{external_id, title, authors, year, url, csl, method}`; `method ∈ {keyword, relevance, embedding}` |
| `fetch_work(external_id)` | deterministic (API + WorkCache) | → `Work` + `abstract?` (OpenAlex inverted-index reconstructed / S2) |
| `extract_claims(scope)` | Claude reasoning | → `Claim[]` `{id, block_id, span, text, has_citation, reference_ids}` |
| `assess_relevance(claim, Work[])` | Claude reasoning | → ranked `Work[]` + rationale (filters search noise) |
| `verify_claim(claim, work)` | Claude reasoning (+ ClaimVerificationCache) | → `{verdict, evidence}`, `verdict ∈ {supported, unsupported, uncertain, unverifiable}` |
| `propose_add_citation(anchor, work)` | deterministic builder | → `EditOp`; **rejects an unresolved/fabricated work** |
| `propose_insert(location, text, citations[])` | Claude drafts text → deterministic builder | → `EditOp`; every new claim must carry ≥1 real citation |
| `propose_rewrite(block_id, new_text, anchor_map)` | Claude drafts text → deterministic builder | → `EditOp` carrying an explicit citation **anchor_map** |
| `validate_citations(before, after)` | deterministic | → `{ok}` or `{violations[]}` |
| `render_view()` / `render_bibliography(style)` | deterministic (citeproc) | → view model / formatted bibliography |

### 4.2 Operations & data types

```
Claim    { id, block_id, span, text, has_citation: bool, reference_ids[] }
Work     { external_id, source, title, authors, year, url, csl, abstract?, method }
Finding  { type: missing_work | uncited_claim | weak_support | unsupported | unverifiable,
           claim_ref?, message, source: Work | null, confidence }
           # verify_claim's `uncertain` verdict surfaces as a `weak_support` finding
EditOp   { type: add_citation | insert_text | rewrite_block | shorten_section | remove_text,
           target,            # block id / anchor / section id
           payload,           # new text, reference, etc.
           anchor_map?,       # for text-changing ops: existing citation id -> its position in
                              # the rewritten node sequence (or "claim removed") — see §2
           added_reference? } # must be a resolved Work for any new claim
```

Findings are **read-only** review output (each linked to a real `Work` or an honest "none
found"). EditOps are **proposed mutations** — nothing is applied until validated and approved.

### 4.3 Workflow (command → actions)

1. **Classify intent** — **one routing LLM call** → `{intent, scope}` (review vs. edit;
   whole paper, a section, a topic).
2. **Dispatch** — code selects the **fixed pipeline** for that intent (no LLM planning;
   the per-intent flows are enumerated in `DESIGN_DECISIONS.md` §6.0c).
3. **Run** — execute the pipeline's steps (LLM steps + API/tool calls); gather results
   (findings and/or candidate EditOps). Per-claim steps fan out in parallel.
4. **Guard (edits only)** — `validate_citations(before, after)`; a violation triggers a
   **coded, bounded retry** of the failed op (≤N attempts, then surfaced honestly) — never
   shown to the user as applied.
5. **Present** — findings inline, or a diff of the proposed change set.
6. **Apply (on approval)** — commit EditOps to the IR **transactionally** (mutate IR + append
   undo history in one commit), then re-render. Review findings need no apply step.

### 4.4 Keeping citations intact across edits + walkthroughs

The crux of non-negotiable #2. Because block content is **inline nodes** (§2), a plain
insert or delete just **splices nodes** — citation nodes keep their identity and order, so
positions need no recomputation. Only a *substantive rewrite* (where text is reflowed, not
just inserted) requires an **anchor_map**: for every citation in the affected text, which
node survives and where it lands — or an explicit "this claim was removed." The deterministic
`validate_citations` then diffs the citation set before/after and enforces: no citation
silently disappears; each surviving citation stays attached to semantically-corresponding
context; any *added* citation references a resolved `Work`. Because the LLM proposes node
splices / a *mapping* rather than freely rewriting stored text, the guard can mechanically
catch drops/detachments.

Three walkthroughs:

- **"Add more citations to the introduction"** — `extract_claims(intro)` → for each uncited
  or weakly-supported claim: `search_external(claim)` → `assess_relevance` → (optional
  `verify_claim`) → `propose_add_citation(anchor, chosen real Work)`. Assemble EditOps →
  `validate_citations` → diff → approve → apply.
- **"Make the intro shorter"** — for each block: Claude drafts shortened text **with an
  anchor_map** for the citations it contains → `propose_rewrite` → `validate_citations`
  guarantees the citations of surviving claims remain attached → diff → approve → apply.
- **Peer review** — `extract_claims(all)`; for existing citations `fetch_work` (abstract) +
  `verify_claim`; for uncited claims and topic gaps `search_external` → `assess_relevance`.
  Output = findings, each grounded in a real `Work` or an honest "no source found"
  (`unverifiable` when no abstract). No mutation.

**Scaling note (not needed for this build):** per-claim steps already fan out in parallel as
plain async calls. If commands ever become genuinely open-ended ("improve the whole paper
however you see fit"), *that entry point alone* could escalate to an orchestrator-workers
pattern — everything else stays a deterministic pipeline (`DESIGN_DECISIONS.md` §6.0c).

---

## 4.5 Rendering the paper & showing diffs (the frontend view)

The user always sees the *current* paper, and edits show as diffs before they're applied.
This is assembled from the IR, not stored pre-rendered:

```mermaid
flowchart LR
    IR[(IR: body text + CSL-JSON refs + anchors)]
    BODY[Body -> HTML<br/>from IR structure]
    CITE["citeproc-py: CSL-JSON + .csl style<br/>-> in-text labels + bibliography, HTML"]
    VM[View model:<br/>body with citations injected at anchors + bibliography]
    UI[React renders view model]

    IR --> BODY --> VM
    IR --> CITE --> VM
    VM --> UI
```

- **Body** renders by walking each block's inline nodes (`TextRun` → text, `CitationNode` →
  the citeproc-rendered label for its reference). The two combine into one **view model**
  the frontend displays.
- **Diff on edit:** build the view model **before** and **after** a proposed operation, diff
  both the prose (text diff) and the citation set (which markers/refs changed). Show inline.
- **Apply & update:** on approval, the operation is applied to the IR, the affected sections
  are re-rendered, and the view updates. The IR is the single source of truth — there is no
  separate rendered copy to keep in sync. (Optional: live preview of a change pre-approval.)

---

## 5. Citation-preservation: the core invariant

The second non-negotiable, enforced structurally rather than by trusting the LLM:

1. Edits are **operations on the IR**, not free-text rewrites.
2. Before/after every operation, the validator computes the set of `(citation_id →
   reference_id, structural position in block content)` and **diffs it**.
3. Rules: no citation may disappear; no citation may detach from meaningful context; any
   *added* citation must reference a real, resolved source.
4. A violating edit is **rejected and retried by the workflow** (coded, bounded — §4.3 step
   4), never silently applied. The user only approves edits that already passed.

This is also what makes "make the intro shorter" safe: text shrinks, but the validator
guarantees the citations that belonged to surviving claims are still attached.

### 5.1 Numbering & sequence — solved by CSL, not by us

Inserting a citation in the middle of the paper never desyncs "[12], [13]…" because **we
never store or manipulate numbers.** The IR holds stable citation IDs and CSL-JSON
references; the literal labels are a *rendering output* recomputed by citeproc over the
final ordered set at render/export time. Insert = add a `Reference` + splice a `CitationNode`
into a block's content; numbering (numeric styles) or "(Author, year)" (author-year styles)
re-derives automatically from node order. This is precisely why the brief mandates CSL — it
makes renumbering a non-problem.

> Appearance order = blocks in order, then nodes within each block — so a spliced
> `CitationNode` lands in the right place automatically; citeproc re-counts on every render.

### 5.2 Undo / change history — designed for, scoped out

Because edits are **operations on the IR** (Section 4), they are naturally
replayable/reversible. A change-history / undo stack therefore falls out of this model at
low cost: keep the ordered list of applied operations, and reverse or replay them.

**Status:** documented product requirement, **not implemented in this build** (out of
assessment scope). Captured here to show the architecture already supports it.

---

## 6. Component / module boundaries

High-level only; internal structure is for the implementation phase.

| Module | Responsibility | Key dependency |
|---|---|---|
| `parser` | PDF → IR (Parse stage): GROBID client, TEI→IR mapper, CSL normalization, ParseReport. PyMuPDF fallback. | GROBID service |
| `validation` | Conditional LLM validate/repair on low-confidence items. | Claude API |
| `references` | Owns the CSL-JSON model and **rendering**: given CSL-JSON + a `.csl` style, uses citeproc-py to produce the styled in-text markers and the formatted bibliography (APA/IEEE/…), re-render after edits, and emit the bibliography at export. Also style detect/select. Does **not** parse PDFs or call search APIs. | citeproc-py + citeproc-py-styles |
| `external` | OpenAlex + S2 client: search, abstract fetch (inverted-index reconstruct), caching. Used by Resolve + Verify. | OpenAlex / S2 |
| `agent` | Workflow engine: intent router, fixed per-intent pipelines, typed operations, LLM step contracts. | Claude API |
| `edit` | Apply operations to IR + citation-preservation validator. | `references` |
| `export` | IR → LaTeX (+ bibliography via CSL). **Text + citations only** — figures/tables/equations are out of scope (see `DESIGN_DECISIONS.md` §7.6); the export states this rather than emitting a silently incomplete paper. | `references` |
| `api` | FastAPI endpoints; session/IR store. | all |
| `web` | React UI: upload, parse view, review, approve, export. | `api` |

Clean boundaries → each is unit-testable in isolation, and "no single giant prompt doing
everything" is satisfied by construction.

### 6.1 IR store (where the data lives)

**Storage shape.** The whole IR is serialized as **one JSON object** in a single JSONB
column, **one row per paper**. CSL-JSON references are the `references[]` list nested inside
it — not a separate store. The caches (`WorkCache`, `ClaimVerificationCache`) are **separate
tables** keyed by external id; an IR reference points into `WorkCache` by `external_id`, so a
work's canonical metadata + abstract are stored once and shared across papers.

**Engine.** Decision follows the **access pattern**, not the data being nested:

- IR is **blob-by-id** (load whole → mutate in memory → save whole; never queried into at the
  DB level). Caches are **KV point lookups**. A document DB's nested-query strength is largely
  unused here.
- **Transactional edits** (mutate IR + append undo history + cache write in one atomic commit)
  protect non-negotiable #2 — no half-applied edits.

| Engine | Verdict |
|---|---|
| **Postgres + JSONB** | **Primary (production).** Blob IR + indexed cache tables in one engine; ACID. |
| MongoDB | Native doc fit, but nested-query/flexible-schema strengths unused; weaker cross-doc transactions. |
| DynamoDB | Great for KV caches, but 400 KB item limit can't hold a full paper IR; limited transactions; lock-in. |
| **SQLite** | **Dev/demo.** Same SQL+JSON model → faithful swap-in for Postgres (de-risks the prod choice). |

Production topology: **Postgres** (system of record) + **Redis** (hot caches) + **S3** (large
artifacts: original PDF, rendered snapshots). See `DESIGN_DECISIONS.md` §7 for full reasoning.

### 6.2 Deployment

**One docker-compose, whole environment.** Frontend, backend, and GROBID each run as a
container; `docker compose up` brings up the entire app for the demo — a single-command
"how to run it." GROBID uses the **lightweight CRF-only image** (text structure + references
is all we need — no figure/table models; the full DL image is many GB). (Dev shortcut:
frontend/backend can run natively against just the GROBID container; compose is the
canonical path.)

**Secrets / config.** Keys: Anthropic API, OpenAlex (**free key now required** — policy
changed Feb 2026), Semantic Scholar (free, 1 req/s). Convention:

- `.env.example` — committed to git; lists every variable with placeholder values, doubles
  as documentation for graders.
- `.env.local` — real keys for dev; **gitignored**, never pushed.

The external client adds **token-bucket throttling per API** (1 req/s for S2) + retry/backoff
on 429, and the `WorkCache` absorbs repeat lookups so dev iterations don't burn quota.

---

## 7. What this enables for testing (core behaviors to cover later)

- **Parse:** structure + metadata + citations extracted correctly on a real arXiv PDF;
  multi-style references; unparseable items surfaced not dropped.
- **CSL round-trip:** CSL-JSON → APA/IEEE render → stable, correct output.
- **Citation preservation:** edits that would drop/detach a citation are rejected.
- **Grounding:** every review finding and every added citation traces to a real API record.

---

## 8. Open design items (carried from DESIGN_DECISIONS.md §8)

- Confidence signal that gates the LLM validation stage — empirical; settle during
  implementation against real GROBID output.

All other items are now decided (see `DESIGN_DECISIONS.md` §8 Resolved): GROBID in Docker
with a single docker-compose for the whole env (§6.2); resolve **eager**; AnyStyle
**deferred**; export = **full LaTeX rebuild**; API mode = **live through the caching client**;
GROBID failure surfaces as an explicit parse failure, PyMuPDF fallback documented as the
extension point (§3).
```

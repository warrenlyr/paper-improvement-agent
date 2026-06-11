# Plan 5: Targeting Fixes, Export Fix & UI Upgrade Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the three user-reported defects (abstract command edited the intro; sparse refs export as `". Tensorflow, ."`; clunky proposal UX) and upgrade the frontend to Tailwind v4 + shadcn/ui with inline diff, sticky action bar, and per-block accept/reject.

**Architecture:** Backend first: the abstract becomes a real IR section (`sec-abstract`) so it is uniformly targetable; intent classification gains an explicit `scope` so a targeting miss produces an honest warning instead of silently editing the whole paper; the citation renderer falls back to `raw_string` for title-less CSL and the TEI mapper extracts URLs; the approve endpoint accepts a block-id subset (re-validated through the citation guard). Frontend second: Tailwind v4 + shadcn/ui foundation, view migration, then the proposal UX rebuilt as inline before/after blocks in the paper body with a sticky bottom bar.

**Tech Stack:** FastAPI + pydantic + citeproc-py + lxml (backend, pytest/respx, `uv run`), React 19 + Vite + Tailwind CSS v4 (`@tailwindcss/vite`) + shadcn/ui (frontend).

---

## Root causes (verified in this session)

1. **"Update the abstract" edited the intro + CNN sections.** The abstract lives only in `DocumentMetadata.abstract` (a string) — never a section, so "Abstract" is absent from the heading list given to `classify_intent`. The classifier returned `section_heading=null`, and `_scope_sections(doc, None)` in `backend/app/agent/commands.py:62` returns **all sections**. The first `MAX_BLOCKS_PER_COMMAND=12` blocks were rewritten (3 intro + 9 CNN blocks — exactly what the user saw).
2. **`[109] . Tensorflow, .` in IEEE export.** For the raw ref `"TensorFlow, Available online: https://www.tensorflow.org."` GROBID emitted only an author `{family: "Tensorflow"}` — no title, no URL (verified in the stored IR). `render_document` formats any `parse_status=="parsed"` CSL as-is; a title-less item renders as a fragment. The TEI mapper also never extracts `<ptr target>` URLs.
3. **UI:** plain React + one hand-rolled `index.css`; diff lives only in the side rail; approve is all-or-nothing.

Decisions (user-approved 2026-06-11): abstract as a **real IR section**; **full** Tailwind + shadcn migration; **per-block** accept/reject with partial-approve backend.

**Executor notes:**
- Repo root: `/Users/warrenliu/Warren/Github/paper-improvement-agent`. Backend commands run from `backend/` with `uv run …`; frontend from `frontend/` with `npm`.
- All work lands on `main` (established convention in this repo). Commit after every task.
- Old papers in the dev DB predate `sec-abstract` / URL extraction — they keep working; re-upload to exercise the new behavior. No data migration needed (IR is blob-by-id).

---

### Task 1: Renderer falls back to raw string for title-less CSL

A CSL item without a title renders as a fabricated-looking fragment. Fall back to the honest `raw_string` — the same path `unparseable` refs already take. Nothing is dropped, nothing is invented.

**Files:**
- Modify: `backend/app/references/render.py:50-56`
- Test: `backend/tests/test_render.py`

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_render.py` (extend the existing top-of-file import from `app.ir.models` with `Reference`):

```python
def test_titleless_csl_renders_raw_string_not_fragment():
    """GROBID sometimes parses a software ref ("TensorFlow, Available online: …")
    as a bare author with no title. Rendering that CSL yields garbage like
    ". Tensorflow, ." — the raw string must be used instead."""
    doc = make_document()
    doc.references.append(
        Reference(
            id="ref-1",
            raw_string="TensorFlow, Available online: https://www.tensorflow.org.",
            csl={"type": "article-journal",
                 "author": [{"family": "Tensorflow", "given": ""}]},
            parse_confidence=0.33,
        )
    )
    doc.citations.append(
        InTextCitation(id="cit-1", reference_ids=["ref-1"],
                       block_id="sec-0/p-0", context_sentence="x")
    )
    doc.sections[0].blocks[0].content.append(CitationNode(citation_id="cit-1"))
    view = render_document(doc, "ieee")
    assert any("tensorflow.org" in entry for entry in view.bibliography)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_render.py::test_titleless_csl_renders_raw_string_not_fragment -v`
Expected: FAIL — no bibliography entry contains "tensorflow.org" (the entry is `[2] . Tensorflow, .`-style).

- [ ] **Step 3: Implement the fallback**

In `backend/app/references/render.py`, replace the loop body that builds `csl_items` (currently `item = dict(ref.csl) if ref.parse_status == "parsed" else {"title": ref.raw_string}`):

```python
    csl_items = []
    for ref in doc.references:
        # A parsed-but-title-less CSL item (e.g. GROBID read "TensorFlow" as a
        # bare author) renders as a fabricated-looking fragment. Fall back to
        # the raw string — the same honest path unparseable refs take.
        if ref.parse_status == "parsed" and ref.csl.get("title"):
            item = dict(ref.csl)
        else:
            item = {"title": ref.raw_string}
        item["id"] = ref.id
        item.setdefault("type", "article-journal")
        csl_items.append(item)
```

- [ ] **Step 4: Run the full render + export suites**

Run: `cd backend && uv run pytest tests/test_render.py tests/test_export.py tests/test_export_api.py -v`
Expected: ALL PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/app/references/render.py backend/tests/test_render.py
git commit -m "fix: title-less CSL references render their raw string, not a fragment"
```

---

### Task 2: TEI mapper extracts URLs into CSL

GROBID emits `<ptr target="https://…"/>` for web references; the mapper drops it today. Extract it as CSL `URL` and type URL-only items as `webpage` so styles render the link.

**Files:**
- Modify: `backend/app/parser/tei_mapper.py:103-145` (`_bibl_to_csl`)
- Test: `backend/tests/test_tei_mapper_refs.py`

- [ ] **Step 1: Write the failing test**

Append to `backend/tests/test_tei_mapper_refs.py` (it already exercises `map_tei_to_document`; add the import if absent: `from app.parser.tei_mapper import map_tei_to_document`):

```python
URL_REF_TEI = """<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <text><body/><back><div><listBibl>
    <biblStruct xml:id="b0">
      <monogr>
        <title level="m">TensorFlow</title>
        <ptr target="https://www.tensorflow.org"/>
        <imprint/>
      </monogr>
    </biblStruct>
  </listBibl></div></back></text>
</TEI>"""


def test_url_extracted_and_webpage_typed():
    doc = map_tei_to_document(URL_REF_TEI, "x.pdf")
    [ref] = doc.references
    assert ref.csl["URL"] == "https://www.tensorflow.org"
    # URL-only source (no DOI, no container) is a web resource, not a journal article
    assert ref.csl["type"] == "webpage"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_tei_mapper_refs.py::test_url_extracted_and_webpage_typed -v`
Expected: FAIL with `KeyError: 'URL'`.

- [ ] **Step 3: Implement URL extraction**

In `_bibl_to_csl` in `backend/app/parser/tei_mapper.py`, after the DOI block and before the `confidence = …` line, add:

```python
    ptr = bibl.find(".//tei:ptr", NS)
    url = (ptr.get("target") or "").strip() if ptr is not None else ""
    if url:
        csl["URL"] = url
        if "DOI" not in csl and "container-title" not in csl:
            # URL with no DOI/venue = software or web page; "webpage" makes
            # citation styles render the URL instead of an empty journal slot.
            csl["type"] = "webpage"
```

- [ ] **Step 4: Run the mapper suites**

Run: `cd backend && uv run pytest tests/test_tei_mapper_refs.py tests/test_tei_mapper_body.py tests/test_tei_mapper_fixtures.py -v`
Expected: ALL PASS (the new key is additive; fixture tests don't assert exact CSL key sets — if one does, the new `URL` key is correct behavior, update that assertion).

- [ ] **Step 5: Commit**

```bash
git add backend/app/parser/tei_mapper.py backend/tests/test_tei_mapper_refs.py
git commit -m "feat: extract reference URLs from TEI into CSL (webpage type)"
```

---

### Task 3: Abstract ships as a real IR section

The abstract becomes section `sec-abstract` (heading "Abstract", one paragraph block), so commands, review, and diff target it with zero special cases. `metadata.abstract` stays as the parse-time snapshot; the view model blanks it when the section exists (no double render); LaTeX export maps the section back to `\begin{abstract}`.

**Files:**
- Modify: `backend/app/parser/tei_mapper.py:29-47` (`map_tei_to_document`)
- Modify: `backend/app/api/viewmodel.py:64-113` (`build_view`)
- Modify: `backend/app/export/latex.py:91-122` (`export_latex`)
- Test: `backend/tests/test_tei_mapper_body.py`, `backend/tests/test_viewmodel_abstract.py` (new), `backend/tests/test_export.py`

- [ ] **Step 1: Write the failing mapper test**

Append to `backend/tests/test_tei_mapper_body.py`:

```python
ABSTRACT_TEI = """<TEI xmlns="http://www.tei-c.org/ns/1.0">
  <teiHeader>
    <profileDesc><abstract><div><p>We study things.</p></div></abstract></profileDesc>
  </teiHeader>
  <text><body>
    <div><head>Intro</head><p>Body text.</p></div>
  </body><back/></text>
</TEI>"""


def test_abstract_becomes_leading_section():
    doc = map_tei_to_document(ABSTRACT_TEI, "x.pdf")
    first = doc.sections[0]
    assert first.id == "sec-abstract"
    assert first.heading == "Abstract"
    assert first.blocks[0].id == "sec-abstract/p-0"
    assert first.blocks[0].content[0].text == "We study things."
    # parse-time snapshot retained for provenance
    assert doc.metadata.abstract == "We study things."
    # body sections unaffected
    assert doc.sections[1].heading == "Intro"
```

(Ensure the file imports `map_tei_to_document` — it already does.)

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && uv run pytest tests/test_tei_mapper_body.py::test_abstract_becomes_leading_section -v`
Expected: FAIL — `doc.sections[0].heading == "Intro"`.

- [ ] **Step 3: Implement in the mapper**

In `backend/app/parser/tei_mapper.py`, restructure `map_tei_to_document` to compute metadata first and prepend the section (add `Block`, `TextRun` to the existing import — already imported):

```python
def map_tei_to_document(tei_xml: str, source_filename: str) -> Document:
    root = etree.fromstring(tei_xml.encode())
    metadata = _map_metadata(root, source_filename)
    references, biblid_to_refid = _map_references(root)
    sections, citations, warnings = _map_body(root, biblid_to_refid)
    if metadata.abstract:
        # The abstract ships as a real leading section so commands/review/diff
        # can target it uniformly. metadata.abstract stays as the parse-time
        # snapshot; the view model and export read the section when present.
        sections.insert(
            0,
            Section(
                id="sec-abstract",
                heading="Abstract",
                blocks=[
                    Block(
                        id="sec-abstract/p-0",
                        content=[TextRun(text=metadata.abstract)],
                    )
                ],
            ),
        )
    total_bibr = len(root.findall(".//tei:ref[@type='bibr']", NS))
    marker_warnings = sum("no matching reference" in w for w in warnings)
    unaccounted = total_bibr - len(citations) - marker_warnings
    if unaccounted > 0:
        warnings.append(
            f"{unaccounted} in-text citation marker(s) occur outside the mapped body prose "
            "(e.g. abstract or footnotes) and were not anchored"
        )
    return Document(
        metadata=metadata,
        sections=sections,
        references=references,
        citations=citations,
        parse_report=ParseReport(warnings=warnings),
    )
```

Run: `cd backend && uv run pytest tests/test_tei_mapper_body.py -v` — the new test passes.

- [ ] **Step 4: Write the failing view-model test**

Create `backend/tests/test_viewmodel_abstract.py`:

```python
from app.api.viewmodel import build_view
from app.ir.models import Block, Section, TextRun
from tests.helpers import make_document


def test_metadata_abstract_passes_through_without_section():
    doc = make_document()
    doc.metadata.abstract = "Snapshot."
    assert build_view(doc, "ieee").abstract == "Snapshot."


def test_abstract_blanked_when_section_exists():
    """When sec-abstract exists the body renders it; the metadata copy is
    blanked so the UI doesn't show the abstract twice."""
    doc = make_document()
    doc.metadata.abstract = "Snapshot."
    doc.sections.insert(
        0,
        Section(id="sec-abstract", heading="Abstract", blocks=[
            Block(id="sec-abstract/p-0", content=[TextRun(text="Snapshot.")]),
        ]),
    )
    vm = build_view(doc, "ieee")
    assert vm.abstract == ""
    assert vm.sections[0].id == "sec-abstract"
```

Run: `cd backend && uv run pytest tests/test_viewmodel_abstract.py -v`
Expected: second test FAILS (`vm.abstract == "Snapshot."`).

- [ ] **Step 5: Implement in the view model**

In `backend/app/api/viewmodel.py` `build_view`, replace `abstract=doc.metadata.abstract,` with:

```python
        # sec-abstract renders in the body; blank the metadata copy so the
        # frontend doesn't show the abstract twice.
        abstract=(
            ""
            if any(s.id == "sec-abstract" for s in doc.sections)
            else doc.metadata.abstract
        ),
```

Run: `cd backend && uv run pytest tests/test_viewmodel_abstract.py -v` — PASS.

- [ ] **Step 6: Write the failing export test**

Append to `backend/tests/test_export.py`:

```python
def test_abstract_section_exports_as_abstract_env():
    doc = make_doc()
    doc.sections.insert(
        0,
        Section(id="sec-abstract", heading="Abstract", blocks=[
            Block(id="sec-abstract/p-0", content=[TextRun(text="We study things.")]),
        ]),
    )
    tex = export_latex(doc, style="ieee")
    assert "\\begin{abstract}" in tex
    assert "We study things." in tex
    assert "\\section{Abstract}" not in tex
```

Run: `cd backend && uv run pytest tests/test_export.py::test_abstract_section_exports_as_abstract_env -v`
Expected: FAIL — `\section{Abstract}` is present.

- [ ] **Step 7: Implement in export**

In `backend/app/export/latex.py`, add a block-rendering helper and use it for both the abstract section and the body loop. Replace `export_latex` with:

```python
def _block_line(block: Block, anchors: dict[str, InTextCitation]) -> str:
    parts = []
    for node in block.content:
        if node.kind == "text":
            parts.append(_escape(node.text))
        else:
            anchor = anchors.get(node.citation_id)
            keys = ",".join(anchor.reference_ids) if anchor else ""
            parts.append(f"\\cite{{{keys}}}")
    return "".join(parts)


def export_latex(doc: Document, style: str = "ieee") -> str:
    anchors = {c.id: c for c in doc.citations}
    abstract_section = next((s for s in doc.sections if s.id == "sec-abstract"), None)
    lines = [
        HEADER_NOTE,
        "\\documentclass{article}",
        f"\\title{{{_escape(doc.metadata.title)}}}",
        f"\\author{{{_escape(', '.join(doc.metadata.authors))}}}",
        "\\begin{document}",
        "\\maketitle",
    ]
    if abstract_section is not None:
        lines.append("\\begin{abstract}")
        for block in abstract_section.blocks:
            lines.append(_block_line(block, anchors))
        lines.append("\\end{abstract}")
    elif doc.metadata.abstract:
        lines += ["\\begin{abstract}", _escape(doc.metadata.abstract), "\\end{abstract}"]
    for section in doc.sections:
        if section.id == "sec-abstract":  # exported above as the abstract env
            continue
        lines.append(f"\\section{{{_escape(section.heading)}}}")
        for block in section.blocks:
            lines.append(_block_line(block, anchors))
            lines.append("")
    order, entries = _bibliography_for_all_refs(doc, style)
    lines.append(f"\\begin{{thebibliography}}{{{len(order)}}}")
    for rid, entry in zip(order, entries):
        lines.append(f"\\bibitem{{{rid}}} {_escape(entry)}")
    lines.append("\\end{thebibliography}")
    lines.append("\\end{document}")
    return "\n".join(lines)
```

- [ ] **Step 8: Run the full backend suite**

Run: `cd backend && uv run pytest -q`
Expected: ALL PASS. If `tests/test_tei_mapper_fixtures.py` asserts section counts/first-section ids on a real GROBID fixture that contains an abstract, those counts legitimately shift by one — update the expectations (the new leading section is the intended behavior), and say so in the commit.

- [ ] **Step 9: Commit**

```bash
git add backend/app/parser/tei_mapper.py backend/app/api/viewmodel.py backend/app/export/latex.py backend/tests/
git commit -m "feat: abstract ships as a real IR section (sec-abstract)"
```

---

### Task 4: Explicit command scope — a targeting miss edits nothing

`IntentClassification` gains `scope: "whole_paper" | "section" | "unknown"`. `unknown` (the model couldn't match the named target to a heading) returns an honest warning and **zero ops** — never a silent whole-paper edit. With Task 3, "Abstract" is now in the heading list, so abstract commands classify as `scope="section", section_heading="Abstract"`.

**Files:**
- Modify: `backend/app/agent/models.py:76-79` (`IntentClassification`)
- Modify: `backend/app/agent/steps.py:106-113` (`CLASSIFY_SYSTEM`)
- Modify: `backend/app/agent/commands.py:68-94` (`run_command`)
- Test: `backend/tests/test_commands.py`

- [ ] **Step 1: Write the failing test + update the scoped test**

In `backend/tests/test_commands.py`, append:

```python
async def test_unknown_scope_edits_nothing():
    """A targeting miss must never silently widen to the whole paper."""
    doc = make_doc()
    steps = steps_for(IntentClassification(intent="rewrite", scope="unknown"))
    proposal = await run_command(doc, "update the abstract", steps=steps,
                                 openalex=FakeSearch([]), s2=FakeSearch([]))
    assert proposal.ops == []
    assert any("nothing was changed" in w.lower() for w in proposal.warnings)
```

And update the existing `test_scope_limits_to_named_section` classification to use the new field:

```python
        IntentClassification(intent="shorten", scope="section", section_heading="Conclusion"),
```

- [ ] **Step 2: Run to verify failure**

Run: `cd backend && uv run pytest tests/test_commands.py -v`
Expected: the two touched tests FAIL with `ValidationError: unexpected keyword argument 'scope'` (pydantic rejects the unknown field).

- [ ] **Step 3: Add `scope` to the model**

In `backend/app/agent/models.py`, replace `IntentClassification`:

```python
class IntentClassification(BaseModel):
    intent: Literal["shorten", "add_citations", "rewrite"]
    # whole_paper: command addresses the entire paper.
    # section: command names a part that matched a heading (section_heading set).
    # unknown: command names a part that matched NO heading — caller must warn,
    #          never widen to the whole paper.
    scope: Literal["whole_paper", "section", "unknown"] = "whole_paper"
    section_heading: str | None = None  # meaningful only when scope == "section"
    instruction: str = ""               # normalized instruction for rewrite intent
```

- [ ] **Step 4: Update the classify prompt**

In `backend/app/agent/steps.py`, replace `CLASSIFY_SYSTEM`:

```python
CLASSIFY_SYSTEM = """You route a user's natural-language command about their research paper
to one fixed pipeline. Intents:
- shorten: the user wants existing prose shorter/tightened
- add_citations: the user wants supporting citations added to existing claims
- rewrite: any other prose-editing instruction (rephrase, clarify, expand, fix tone)
Scope:
- scope="section" with section_heading set to the EXACT heading copied verbatim from the
  provided list, when the command targets one part of the paper that matches a heading.
- scope="whole_paper" ONLY when the command clearly addresses the entire paper.
- scope="unknown" when the command targets a specific part you cannot match to any provided
  heading. NEVER guess a heading and NEVER widen an unmatched target to the whole paper.
For rewrite, put the user's instruction in 'instruction'. You only classify — you never
execute anything."""
```

- [ ] **Step 5: Honor scope in `run_command`**

In `backend/app/agent/commands.py`, replace the top of `run_command` (the classification + scoping lines) with:

```python
    classification = await steps.classify_intent(
        command, [s.heading for s in doc.sections]
    )
    if classification.scope == "unknown":
        # Honest no-op: a targeting miss must never become a whole-paper edit.
        return CommandProposal(
            intent=classification.intent,
            warnings=[
                "Couldn't match the command to a part of this paper — nothing was "
                "changed. Try naming a section heading exactly as it appears."
            ],
        )
    heading = (
        classification.section_heading if classification.scope == "section" else None
    )
    sections = _scope_sections(doc, heading)
```

(The rest of `run_command` and `_scope_sections` stay unchanged.)

- [ ] **Step 6: Run the command + steps + API suites**

Run: `cd backend && uv run pytest tests/test_commands.py tests/test_steps.py tests/test_command_steps.py tests/test_command_api.py -v`
Expected: ALL PASS (existing tests construct `IntentClassification(intent=…)` and get the safe `whole_paper` default).

- [ ] **Step 7: Commit**

```bash
git add backend/app/agent/models.py backend/app/agent/steps.py backend/app/agent/commands.py backend/tests/test_commands.py
git commit -m "feat: explicit command scope — unmatched targets edit nothing"
```

---

### Task 5: Partial approve — apply a selected subset of proposed blocks

`POST …/approve` accepts an optional `{"block_ids": […]}`. The selected subset is filtered from the stored ops, re-validated through `validate_change` against the CURRENT IR, applied, and recorded. Omitted body = apply everything (backwards compatible). Skipped blocks are discarded with the command (status `applied` closes it).

**Files:**
- Modify: `backend/app/store/db.py` (commands schema + `_ensure_column`)
- Modify: `backend/app/store/commands.py` (`CommandRecord.applied_block_ids`, `mark_applied`)
- Modify: `backend/app/api/commands.py` (`ApproveRequest`, response field, filter logic)
- Test: `backend/tests/test_command_api.py`, `backend/tests/test_command_store.py`

- [ ] **Step 1: Write the failing store test**

Append to `backend/tests/test_command_store.py`:

```python
def test_mark_applied_records_block_subset(tmp_path):
    store = make_store(tmp_path)
    store.create("c1", "p1", "shorten it")
    store.mark_applied("c1", ["sec-1/p-2"])
    rec = store.get("c1")
    assert rec.status == CommandStatus.APPLIED
    assert rec.applied_block_ids == ["sec-1/p-2"]
```

Run: `cd backend && uv run pytest tests/test_command_store.py -v`
Expected: FAIL with `AttributeError: 'CommandStore' object has no attribute 'mark_applied'`.

- [ ] **Step 2: Implement schema + store**

In `backend/app/store/db.py`: add `applied_block_ids TEXT,` to the `commands` table in `SCHEMA` (after `warnings   TEXT,`), and add to `connect`:

```python
    _ensure_column(conn, "commands", "applied_block_ids", "TEXT")
```

In `backend/app/store/commands.py`:
- Add to `CommandRecord`: `applied_block_ids: list[str] | None = None`
- Update `_COLS = "id, paper_id, command, intent, status, error, ops, diff, warnings, applied_block_ids"`
- In `_to_record`, add after `warnings=…`:

```python
        applied_block_ids=json.loads(row[9]) if row[9] else None,
```

- Add the method to `CommandStore`:

```python
    def mark_applied(self, command_id: str, applied_block_ids: list[str]) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE commands SET status = ?, applied_block_ids = ? WHERE id = ?",
                (CommandStatus.APPLIED, json.dumps(applied_block_ids), command_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"mark_applied: no command with id {command_id!r}")
```

Run: `cd backend && uv run pytest tests/test_command_store.py -v` — PASS.

- [ ] **Step 3: Write the failing API tests**

Append to `backend/tests/test_command_api.py`:

```python
def test_partial_approve_applies_only_selected_blocks(tmp_path, simple_doc):
    simple_doc.sections[0].blocks.append(
        Block(id="sec-1/p-2", content=[TextRun(text="Second paragraph.")])
    )
    claude = QueueClaude([
        IntentClassification(intent="shorten"),
        RewriteDraft(new_text="One. [[cit-1]]", anchor_map={"cit-1": "kept"}),
        RewriteDraft(new_text="Two."),
    ])
    client, app = make_client(tmp_path, claude)
    seed_ready_paper(app, simple_doc)
    client.post("/api/papers/p1/command", json={"command": "shorten it"})
    cid = client.get("/api/papers/p1/command").json()["id"]
    ok = client.post(f"/api/papers/p1/command/{cid}/approve",
                     json={"block_ids": ["sec-1/p-2"]})
    assert ok.status_code == 200
    assert ok.json()["applied_block_ids"] == ["sec-1/p-2"]
    paper = client.get("/api/papers/p1?style=ieee").json()["paper"]
    texts = ["".join(r.get("text") or "" for r in b["runs"])
             for b in paper["sections"][0]["blocks"]]
    assert texts[0].startswith("Cited claim")  # skipped block untouched
    assert texts[1] == "Two."                  # selected block applied


def test_approve_rejects_unknown_or_empty_block_ids(tmp_path, simple_doc):
    claude = QueueClaude([
        IntentClassification(intent="shorten"),
        RewriteDraft(new_text="Short. [[cit-1]]", anchor_map={"cit-1": "kept"}),
    ])
    client, app = make_client(tmp_path, claude)
    seed_ready_paper(app, simple_doc)
    client.post("/api/papers/p1/command", json={"command": "shorten it"})
    cid = client.get("/api/papers/p1/command").json()["id"]
    assert client.post(f"/api/papers/p1/command/{cid}/approve",
                       json={"block_ids": ["sec-9/p-9"]}).status_code == 400
    assert client.post(f"/api/papers/p1/command/{cid}/approve",
                       json={"block_ids": []}).status_code == 400
    # still approvable afterwards — failed selections must not consume the proposal
    assert client.post(f"/api/papers/p1/command/{cid}/approve").status_code == 200
```

Run: `cd backend && uv run pytest tests/test_command_api.py -v`
Expected: the two new tests FAIL (no `applied_block_ids` field; selection ignored).

- [ ] **Step 4: Implement the API**

In `backend/app/api/commands.py`:

Add after `CommandRequest`:

```python
class ApproveRequest(BaseModel):
    block_ids: list[str] | None = None  # None/omitted = apply every proposed block
```

Add to `CommandResponse`: `applied_block_ids: list[str] | None = None`, and to `_to_response`: `applied_block_ids=rec.applied_block_ids,`.

Replace `approve_command` with:

```python
@router.post("/{command_id}/approve", response_model=CommandResponse)
async def approve_command(
    paper_id: str, command_id: str, request: Request, body: ApproveRequest | None = None
) -> CommandResponse:
    state = request.app.state
    rec = state.commands.get(command_id)
    if rec is None or rec.paper_id != paper_id:
        raise HTTPException(status_code=404, detail="unknown command id")
    if rec.status != CommandStatus.PROPOSED:
        raise HTTPException(status_code=409, detail=f"command is {rec.status}, not proposed")
    ops = rec.ops
    if body is not None and body.block_ids is not None:
        wanted = set(body.block_ids)
        if not wanted:
            raise HTTPException(status_code=400, detail="block_ids is empty — nothing selected")
        unknown = sorted(wanted - {op.block_id for op in rec.ops})
        if unknown:
            raise HTTPException(status_code=400, detail=f"unknown block ids: {unknown}")
        ops = [op for op in rec.ops if op.block_id in wanted]
    doc = state.papers.load_ir(paper_id)
    after = apply_ops(doc, ops)
    violations = validate_change(doc, after, ops)
    if violations:
        state.commands.set_status(command_id, CommandStatus.FAILED,
                                  error="; ".join(violations))
        raise HTTPException(status_code=409, detail={"violations": violations})
    # two commits (save IR, flip status); combined-tx is a prod hardening item
    state.papers.save_ir(paper_id, after)
    state.commands.mark_applied(command_id, [op.block_id for op in ops])
    logger.info("command applied paper=%s command=%s ops=%d/%d", paper_id, command_id,
                len(ops), len(rec.ops))
    return _to_response(state.commands.get(command_id))
```

- [ ] **Step 5: Run the API suite**

Run: `cd backend && uv run pytest tests/test_command_api.py tests/test_command_store.py -v`
Expected: ALL PASS.

- [ ] **Step 6: Full backend gate + commit**

Run: `cd backend && uv run pytest -q && uv run ruff check .`
Expected: ALL PASS, no lint errors.

```bash
git add backend/app/store/db.py backend/app/store/commands.py backend/app/api/commands.py backend/tests/
git commit -m "feat: partial approve — apply a selected subset of proposed blocks"
```

---

### Task 6: Tailwind v4 + shadcn/ui foundation

Tooling only: Tailwind v4 via `@tailwindcss/vite`, `@/` path alias, shadcn init + the components later tasks use. After this task the app builds and runs but looks unstyled (old class names are inert) — Task 7 restyles immediately after.

**Files:**
- Modify: `frontend/package.json` (via npm installs), `frontend/vite.config.ts`, `frontend/tsconfig.json`, `frontend/tsconfig.app.json`, `frontend/src/index.css`, `frontend/eslint.config.js`
- Create (generated): `frontend/components.json`, `frontend/src/lib/utils.ts`, `frontend/src/components/ui/*.tsx`

- [ ] **Step 1: Install Tailwind v4**

```bash
cd frontend && npm install tailwindcss @tailwindcss/vite
```

- [ ] **Step 2: Wire Vite + the `@` alias**

Replace `frontend/vite.config.ts` with:

```ts
import path from 'node:path'
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { '@': path.resolve(__dirname, './src') },
  },
  server: {
    proxy: {
      '/api': 'http://localhost:8000',
    },
  },
})
```

- [ ] **Step 3: Add TS paths**

Replace `frontend/tsconfig.json` with:

```json
{
  "files": [],
  "references": [
    { "path": "./tsconfig.app.json" },
    { "path": "./tsconfig.node.json" }
  ],
  "compilerOptions": {
    "baseUrl": ".",
    "paths": { "@/*": ["./src/*"] }
  }
}
```

In `frontend/tsconfig.app.json`, add inside `compilerOptions` (after `"skipLibCheck": true,`):

```json
    "baseUrl": ".",
    "paths": { "@/*": ["./src/*"] },
```

- [ ] **Step 4: Replace the stylesheet**

Replace the entire contents of `frontend/src/index.css` with:

```css
@import "tailwindcss";
```

- [ ] **Step 5: Initialize shadcn and add components**

```bash
cd frontend && npx shadcn@latest init -y -b neutral
npx shadcn@latest add -y button card badge textarea alert separator progress
```

This generates `components.json`, `src/lib/utils.ts`, theme variables in `index.css`, and `src/components/ui/{button,card,badge,textarea,alert,separator,progress}.tsx`. If `init` errors on auto-detection, the answers are: framework Vite, base color neutral, CSS variables yes, css file `src/index.css`, alias `@/components` + `@/lib/utils`.

- [ ] **Step 6: Re-add the anchor-offset rule**

Append to `frontend/src/index.css` (sticky header must not cover `#sec-N/p-M` / `#ref-N` scroll targets):

```css
@layer base {
  [id] {
    scroll-margin-top: 5rem;
  }
}
```

- [ ] **Step 7: Build + lint**

Run: `cd frontend && npm run build`
Expected: success.
Run: `npm run lint` — if it reports `react-refresh/only-export-components` inside `src/components/ui/`, add `'src/components/ui'` to the ignores in `frontend/eslint.config.js` (generated library code, not app components), e.g. extend the existing `globalIgnores([...])`/`ignores` array with `'src/components/ui/**'`. Re-run until clean.

- [ ] **Step 8: Commit**

```bash
git add frontend
git commit -m "chore(frontend): Tailwind v4 + shadcn/ui foundation"
```

---

### Task 7: Migrate views to shadcn/Tailwind

Restyle App shell, upload, paper pane, parse report, references, and the review panel. **CommandPanel is intentionally left untouched** — Task 8 rebuilds it as part of the proposal UX (it stays functional, just unstyled for this one commit). Behavior must not change anywhere: same polling, same props, same text.

**Files:**
- Modify: `frontend/src/App.tsx`, `frontend/src/views/UploadView.tsx`, `frontend/src/views/ParseView.tsx`, `frontend/src/views/ReviewPanel.tsx`

- [ ] **Step 1: Rewrite `App.tsx`**

Keep all state/effects/handlers exactly as they are (lines 11-67); replace only the rendered JSX from `let content` down:

```tsx
import { useEffect, useState } from 'react'
import { getPaper, uploadPaper } from './api/client'
import type { PaperResponse } from './api/types'
import { UploadView } from './views/UploadView'
import { ParseView } from './views/ParseView'
import { Alert, AlertDescription } from '@/components/ui/alert'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'

const POLL_MS = 1500

const STYLES = ['ieee', 'apa', 'vancouver']

export default function App() {
  // …existing state, polling effect, handleUpload, reset, refetch — UNCHANGED…

  let content
  if (!paperId) {
    content = (
      <div className="mx-auto max-w-xl space-y-4 px-4 py-16">
        <UploadView onUpload={handleUpload} busy={uploading} />
        {uploadError && (
          <Alert variant="destructive">
            <AlertDescription>{uploadError}</AlertDescription>
          </Alert>
        )}
      </div>
    )
  } else if (!response || response.status === 'parsing' || response.status === 'resolving') {
    content = (
      <Card className="mx-auto mt-16 max-w-xl">
        <CardContent className="space-y-3 pt-6">
          {uploadError ? (
            <>
              <p className="text-sm text-destructive">
                Lost contact with the server: {uploadError}
              </p>
              <Button variant="outline" onClick={reset}>Start over</Button>
            </>
          ) : response?.status === 'resolving' ? (
            <>
              <p className="text-sm">
                Resolving references against OpenAlex / Semantic Scholar…
                {response.progress_total ? (
                  <strong> {response.progress_done ?? 0}/{response.progress_total}</strong>
                ) : null}
              </p>
              <Progress
                value={
                  response.progress_total
                    ? (100 * (response.progress_done ?? 0)) / response.progress_total
                    : 0
                }
              />
            </>
          ) : (
            <p className="text-sm">Parsing PDF with GROBID…</p>
          )}
        </CardContent>
      </Card>
    )
  } else if (response.status === 'failed') {
    content = (
      <Card className="mx-auto mt-16 max-w-xl">
        <CardContent className="space-y-3 pt-6">
          <p className="text-sm text-destructive">Parse failed: {response.error}</p>
          <Button variant="outline" onClick={reset}>Try another PDF</Button>
        </CardContent>
      </Card>
    )
  } else {
    content = response.paper && (
      <ParseView paper={response.paper} paperId={paperId} onApplied={refetch} />
    )
  }

  return (
    <div className="min-h-screen bg-muted/40 text-foreground">
      <header className="sticky top-0 z-40 border-b bg-background/95 backdrop-blur">
        <div className="mx-auto flex h-14 max-w-7xl items-center justify-between px-4">
          <span className="font-semibold tracking-tight">Paper Improvement Agent</span>
          {paperId && response?.status === 'ready' && (
            <div className="flex items-center gap-2">
              <label className="flex items-center gap-2 text-sm text-muted-foreground">
                Style
                <select
                  className="h-9 rounded-md border border-input bg-background px-2 text-sm"
                  value={style}
                  onChange={(e) => setStyle(e.target.value)}
                >
                  {STYLES.map((s) => (
                    <option key={s} value={s}>{s.toUpperCase()}</option>
                  ))}
                </select>
              </label>
              <Button
                variant="outline"
                size="sm"
                onClick={() =>
                  window.open(`/api/papers/${paperId}/export?style=${style}`, '_blank')
                }
              >
                Export LaTeX
              </Button>
              <Button variant="outline" size="sm" onClick={reset}>New paper</Button>
            </div>
          )}
        </div>
      </header>
      <main>{content}</main>
    </div>
  )
}
```

- [ ] **Step 2: Rewrite `UploadView.tsx`**

```tsx
import { useRef, useState } from 'react'
import { Button } from '@/components/ui/button'
import {
  Card, CardContent, CardDescription, CardHeader, CardTitle,
} from '@/components/ui/card'

interface Props {
  onUpload: (file: File) => void
  busy: boolean
}

export function UploadView({ onUpload, busy }: Props) {
  const inputRef = useRef<HTMLInputElement>(null)
  const [fileName, setFileName] = useState<string | null>(null)

  return (
    <Card>
      <CardHeader>
        <CardTitle className="text-2xl">Improve your paper</CardTitle>
        <CardDescription>
          Upload a research paper PDF to parse its structure, resolve its citations, and run
          an AI peer review of its claims.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <input
          ref={inputRef}
          type="file"
          accept="application/pdf"
          disabled={busy}
          className="block w-full cursor-pointer text-sm text-muted-foreground file:mr-3 file:cursor-pointer file:rounded-md file:border-0 file:bg-secondary file:px-3 file:py-2 file:text-sm file:font-medium file:text-secondary-foreground"
          onChange={(e) => setFileName(e.target.files?.[0]?.name ?? null)}
        />
        <Button
          className="w-full"
          disabled={busy || !fileName}
          onClick={() => {
            const file = inputRef.current?.files?.[0]
            if (file) onUpload(file)
          }}
        >
          {busy ? 'Uploading…' : 'Upload & parse'}
        </Button>
      </CardContent>
    </Card>
  )
}
```

- [ ] **Step 3: Rewrite `ParseView.tsx`**

Same structure and props as today (still imports the untouched `CommandPanel`); note the block-id regex now also matches `sec-abstract/p-0`:

```tsx
import type { PaperVM, ReferenceVM } from '../api/types'
import { Badge } from '@/components/ui/badge'
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card'
import { CommandPanel } from './CommandPanel'
import { ReviewPanel } from './ReviewPanel'

const truncate = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + '…' : s)

const LINK_CLASS = 'text-primary underline-offset-2 hover:underline'

function WarningText({
  text,
  refById,
}: {
  text: string
  refById: Map<string, ReferenceVM>
}) {
  // sec-[\w-]+ also matches the synthetic abstract section (sec-abstract/p-0)
  const parts = text.split(/(\bref-\d+\b|\bsec-[\w-]+\/p-\d+\b)/g)
  return (
    <>
      {parts.map((part, i) => {
        const ref = refById.get(part)
        if (ref) {
          const label = ref.title
            ? `${truncate(ref.title, 60)}${ref.year ? ` (${ref.year})` : ''}`
            : part
          return (
            <a key={i} className={LINK_CLASS} href={`#${part}`}>{label}</a>
          )
        }
        if (/^sec-[\w-]+\/p-\d+$/.test(part)) {
          return (
            <a key={i} className={LINK_CLASS} href={`#${part}`}>{part}</a>
          )
        }
        return <span key={i}>{part}</span>
      })}
    </>
  )
}

interface Props {
  paper: PaperVM
  paperId: string
  onApplied: () => void
}

export function ParseView({ paper, paperId, onApplied }: Props) {
  return (
    <div className="mx-auto grid max-w-7xl gap-6 px-4 py-6 lg:grid-cols-[minmax(0,1fr)_380px]">
      <article className="space-y-8 rounded-xl border bg-background p-6 shadow-sm sm:p-8">
        <header className="space-y-2">
          <h1 className="text-2xl font-semibold leading-snug">{paper.title}</h1>
          <p className="text-sm text-muted-foreground">{paper.authors.join(', ')}</p>
        </header>

        {paper.abstract && (
          <section className="space-y-2">
            <h2 className="text-lg font-semibold">Abstract</h2>
            <p className="leading-7">{paper.abstract}</p>
          </section>
        )}

        {paper.sections.map((section) => (
          <section key={section.id} className="space-y-3">
            <h2 className="text-lg font-semibold">
              {section.heading || '(untitled section)'}
            </h2>
            {section.blocks.map((block) => (
              <p key={block.id} id={block.id} className="leading-7">
                {block.runs.map((run, i) =>
                  run.kind === 'text' ? (
                    <span key={i}>{run.text}</span>
                  ) : (
                    <a
                      key={i}
                      className="font-medium text-primary"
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

        <section className="space-y-3">
          <h2 className="text-lg font-semibold">References ({paper.references.length})</h2>
          <ul className="space-y-2 text-sm">
            {paper.references.map((ref) => (
              <ReferenceItem key={ref.id} reference={ref} />
            ))}
          </ul>
        </section>

        <section className="space-y-3">
          <h2 className="text-lg font-semibold">
            Bibliography ({paper.style.toUpperCase()}, cited entries)
          </h2>
          <ul className="space-y-1 text-sm text-muted-foreground">
            {paper.bibliography.map((entry, i) => (
              <li key={i}>{entry}</li>
            ))}
          </ul>
        </section>
      </article>

      <aside className="space-y-4 lg:sticky lg:top-20 lg:max-h-[calc(100vh-6rem)] lg:self-start lg:overflow-y-auto">
        <ReportPanel paper={paper} />
        <CommandPanel paperId={paperId} onApplied={onApplied} />
        <ReviewPanel paperId={paperId} />
      </aside>
    </div>
  )
}

function ReportPanel({ paper }: { paper: PaperVM }) {
  const r = paper.parse_report
  const refById = new Map(paper.references.map((ref) => [ref.id, ref]))
  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-base">Parse report</CardTitle>
      </CardHeader>
      <CardContent className="space-y-2 text-sm">
        <p>
          Overall confidence: <strong>{(r.overall_confidence * 100).toFixed(0)}%</strong>
          {' · '}unparseable: {r.unparseable_refs.length}
          {' · '}low-confidence: {r.low_confidence_items.length}
        </p>
        {r.suspected_missing.length > 0 && (
          <details open>
            <summary className="cursor-pointer font-medium">
              Suspected missed citations ({r.suspected_missing.length})
            </summary>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-muted-foreground">
              {r.suspected_missing.map((s, i) => (
                <li key={i}><WarningText text={s} refById={refById} /></li>
              ))}
            </ul>
          </details>
        )}
        {r.warnings.length > 0 && (
          <details>
            <summary className="cursor-pointer font-medium">
              Warnings ({r.warnings.length})
            </summary>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-muted-foreground">
              {r.warnings.map((w, i) => (
                <li key={i}><WarningText text={w} refById={refById} /></li>
              ))}
            </ul>
          </details>
        )}
      </CardContent>
    </Card>
  )
}

function ReferenceItem({ reference }: { reference: ReferenceVM }) {
  const res = reference.resolution
  return (
    <li id={reference.id} className="leading-6">
      <span>
        {reference.title ?? reference.raw_string}
        {reference.year ? ` (${reference.year})` : ''}
      </span>{' '}
      {reference.parse_status === 'unparseable' && (
        <Badge variant="destructive">unparseable</Badge>
      )}
      {!reference.cited && <Badge variant="secondary">uncited</Badge>}
      {res.status === 'resolved' && res.url && (
        <a href={res.url} target="_blank" rel="noreferrer">
          <Badge>
            {res.source === 'openalex' ? 'OpenAlex' : 'Semantic Scholar'}
            {typeof res.match_confidence === 'number' &&
              ` ${(res.match_confidence * 100).toFixed(0)}%`}
          </Badge>
        </a>
      )}
      {res.status === 'unresolved' && <Badge variant="outline">unresolved</Badge>}
      {res.status === 'pending' && <Badge variant="secondary">not resolved yet</Badge>}
    </li>
  )
}
```

- [ ] **Step 4: Rewrite `ReviewPanel.tsx`**

Keep all state/effects/handlers (lines 23-60) unchanged; restyle the JSX:

```tsx
import { useEffect, useRef, useState } from 'react'
import { getReview, requestReview } from '../api/client'
import type { FindingType, FindingVM, ReviewResponse } from '../api/types'
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Progress } from '@/components/ui/progress'

const POLL_MS = 2000

const TYPE_LABELS: Record<FindingType, string> = {
  unsupported: 'Unsupported claims',
  weak_support: 'Weakly supported claims',
  unverifiable: 'Unverifiable claims',
  uncited_claim: 'Uncited claims with candidate sources',
  missing_work: 'Uncited claims — no source found',
}

const TYPE_ORDER: FindingType[] = [
  'unsupported', 'weak_support', 'unverifiable', 'uncited_claim', 'missing_work',
]

export function ReviewPanel({ paperId }: { paperId: string }) {
  // …existing state, polling effect, start() — UNCHANGED…

  if (!review || review.status === 'failed') {
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-base">Peer review</CardTitle>
          <CardDescription>
            Extracts claims and checks them against real OpenAlex / Semantic Scholar records.
          </CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {review?.status === 'failed' && (
            <p className="text-sm text-destructive">Review failed: {review.error}</p>
          )}
          {error && <p className="text-sm text-destructive">{error}</p>}
          <Button className="w-full" onClick={start} disabled={busy}>
            {busy ? 'Starting…' : review ? 'Retry review' : 'Run peer review'}
          </Button>
        </CardContent>
      </Card>
    )
  }

  if (review.status === 'running') {
    const total = review.progress_total ?? 0
    return (
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-base">Peer review</CardTitle>
        </CardHeader>
        <CardContent className="space-y-3">
          {total > 0 ? (
            <>
              <p className="text-sm">
                Checking claims… <strong>{review.progress_done ?? 0}/{total}</strong>
              </p>
              <Progress value={(100 * (review.progress_done ?? 0)) / total} />
            </>
          ) : (
            <p className="text-sm">Extracting claims…</p>
          )}
          {error && <p className="text-sm text-destructive">{error}</p>}
        </CardContent>
      </Card>
    )
  }

  const result = review.result
  if (!result) return null
  const grouped = TYPE_ORDER.map(
    (t) => [t, result.findings.filter((f) => f.type === t)] as const,
  ).filter(([, fs]) => fs.length > 0)

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-base">Peer review</CardTitle>
        <CardDescription>
          {result.stats.claims_total} claims checked · {result.stats.supported} supported ·{' '}
          {result.findings.length} findings
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        {grouped.length === 0 && (
          <p>No issues found — every checked claim was supported by its cited source.</p>
        )}
        {grouped.map(([type, findings]) => (
          <details key={type} open>
            <summary className="cursor-pointer font-medium">
              {TYPE_LABELS[type]} ({findings.length})
            </summary>
            <ul className="mt-2 space-y-3">
              {findings.map((f, i) => (
                <FindingItem key={i} finding={f} />
              ))}
            </ul>
          </details>
        ))}
        <Button variant="outline" className="w-full" onClick={start} disabled={busy}>
          Re-run review
        </Button>
      </CardContent>
    </Card>
  )
}

function FindingItem({ finding }: { finding: FindingVM }) {
  return (
    <li className="space-y-1 rounded-md border p-2">
      <blockquote className="border-l-2 pl-2 italic text-muted-foreground">
        “{finding.claim_text}”
      </blockquote>
      <p>{finding.message}</p>
      <p className="flex flex-wrap items-center gap-1">
        {finding.source ? (
          <>
            <a
              className="text-primary underline-offset-2 hover:underline"
              href={finding.source.url ?? '#'}
              target="_blank"
              rel="noreferrer"
            >
              {finding.source.title}
              {finding.source.year ? ` (${finding.source.year})` : ''}
            </a>
            <Badge variant="secondary">
              {finding.source.source === 'openalex' ? 'OpenAlex' : 'Semantic Scholar'}
            </Badge>
            <Badge variant="secondary">{finding.source.method} search</Badge>
          </>
        ) : (
          <Badge variant="outline">no source found</Badge>
        )}
        {finding.block_id && (
          <a
            className="text-primary underline-offset-2 hover:underline"
            href={`#${finding.block_id}`}
          >
            go to paragraph
          </a>
        )}
      </p>
    </li>
  )
}
```

- [ ] **Step 5: Build, lint, eyeball**

Run: `cd frontend && npm run build && npm run lint`
Expected: success and clean. Then `npm run dev` (backend on :8000 via compose or uvicorn) and verify: upload card, progress card, paper pane with citation links, report/review cards. The command panel is plain — expected until Task 8.

- [ ] **Step 6: Commit**

```bash
git add frontend/src
git commit -m "feat(frontend): migrate views to shadcn/Tailwind"
```

---

### Task 8: Inline proposal diff, per-block accept, sticky action bar

Proposal state moves into a `useCommand` hook hosted by `ParseView`. Changed paragraphs render inline in the paper body as before/after with an Accept/Skip toggle; a fixed bottom bar applies the selection via partial approve. `CommandPanel` becomes input + status + warnings only.

**Files:**
- Create: `frontend/src/hooks/useCommand.ts`, `frontend/src/views/ProposedBlock.tsx`, `frontend/src/views/ProposalBar.tsx`
- Modify: `frontend/src/api/types.ts`, `frontend/src/api/client.ts`, `frontend/src/views/CommandPanel.tsx`, `frontend/src/views/ParseView.tsx`

- [ ] **Step 1: Extend API types + client**

In `frontend/src/api/types.ts`, add to `CommandResponse`:

```ts
  applied_block_ids?: string[] | null
```

In `frontend/src/api/client.ts`, replace `resolveCommand`:

```ts
export async function resolveCommand(
  paperId: string,
  commandId: string,
  action: 'approve' | 'reject',
  blockIds?: string[],
): Promise<CommandResponse> {
  const resp = await fetch(`/api/papers/${paperId}/command/${commandId}/${action}`, {
    method: 'POST',
    ...(action === 'approve' && blockIds
      ? {
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ block_ids: blockIds }),
        }
      : {}),
  })
  if (!resp.ok) {
    const detail = await resp.json().then((b) => b.detail).catch(() => resp.status)
    throw new Error(`${action} failed: ${JSON.stringify(detail)}`)
  }
  return resp.json()
}
```

- [ ] **Step 2: Create the hook**

Create `frontend/src/hooks/useCommand.ts` (polling logic lifted verbatim from today's CommandPanel):

```ts
import { useEffect, useRef, useState } from 'react'
import { getCommand, requestCommand, resolveCommand } from '../api/client'
import type { CommandResponse } from '../api/types'

const POLL_MS = 2000

export function useCommand(paperId: string, onApplied: () => void) {
  const [cmd, setCmd] = useState<CommandResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [selected, setSelected] = useState<Set<string>>(new Set())
  const timerRef = useRef<number | undefined>(undefined)

  useEffect(() => {
    if (cmd?.status !== 'running') return
    let cancelled = false
    const tick = async () => {
      try {
        const resp = await getCommand(paperId)
        if (cancelled) return
        setCmd(resp)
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
  }, [paperId, cmd?.status])

  // a fresh proposal starts with every changed block accepted
  const cmdId = cmd?.id
  const cmdStatus = cmd?.status
  useEffect(() => {
    if (cmdStatus === 'proposed' && cmd) {
      setSelected(new Set(cmd.diff.map((d) => d.block_id)))
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [cmdId, cmdStatus])

  const propose = async (text: string) => {
    if (!text) return
    setError(null)
    setBusy(true)
    try {
      setCmd(await requestCommand(paperId, text))
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  const toggle = (blockId: string) =>
    setSelected((prev) => {
      const next = new Set(prev)
      if (next.has(blockId)) next.delete(blockId)
      else next.add(blockId)
      return next
    })

  const decide = async (action: 'approve' | 'reject') => {
    if (!cmd) return
    setBusy(true)
    setError(null)
    try {
      const all = cmd.diff.map((d) => d.block_id)
      const ids = all.filter((id) => selected.has(id))
      const resp = await resolveCommand(
        paperId,
        cmd.id,
        action,
        // full selection = plain approve (backwards-compatible request shape)
        action === 'approve' && ids.length < all.length ? ids : undefined,
      )
      setCmd(resp)
      if (resp.status === 'applied') onApplied()
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  return { cmd, error, busy, selected, propose, toggle, decide }
}
```

- [ ] **Step 3: Create `ProposedBlock.tsx`**

```tsx
import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import type { BlockDiffVM } from '../api/types'

export function ProposedBlock({
  diff,
  accepted,
  onToggle,
}: {
  diff: BlockDiffVM
  accepted: boolean
  onToggle: () => void
}) {
  return (
    <div
      id={diff.block_id}
      className={`space-y-2 rounded-lg border p-3 ${
        accepted ? 'border-green-400/60 bg-green-50/40' : 'border-dashed opacity-75'
      }`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
          Proposed change
        </span>
        <Button size="sm" variant={accepted ? 'default' : 'outline'} onClick={onToggle}>
          {accepted ? 'Accepted' : 'Skipped'}
        </Button>
      </div>
      {diff.before_text && (
        <p className="rounded bg-red-50 p-2 leading-7 text-red-900/70 line-through decoration-red-400/60">
          {diff.before_text}
        </p>
      )}
      <p className="rounded bg-green-50 p-2 leading-7 text-green-950">{diff.after_text}</p>
      {(diff.citations_added.length > 0 || diff.citations_removed.length > 0) && (
        <p className="flex flex-wrap gap-1">
          {diff.citations_added.map((c, i) => (
            <Badge key={`a${i}`}>+ {c}</Badge>
          ))}
          {diff.citations_removed.map((c, i) => (
            <Badge key={`r${i}`} variant="destructive">− {c}</Badge>
          ))}
        </p>
      )}
    </div>
  )
}
```

- [ ] **Step 4: Create `ProposalBar.tsx`**

```tsx
import { Button } from '@/components/ui/button'

export function ProposalBar({
  total,
  selectedCount,
  busy,
  onApply,
  onReject,
}: {
  total: number
  selectedCount: number
  busy: boolean
  onApply: () => void
  onReject: () => void
}) {
  return (
    <div className="fixed inset-x-0 bottom-0 z-50 border-t bg-background/95 backdrop-blur">
      <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3">
        <p className="text-sm">
          <strong>{selectedCount}</strong> of {total} change{total === 1 ? '' : 's'} accepted —
          skipped changes are discarded. Nothing is applied until you decide.
        </p>
        <div className="flex gap-2">
          <Button variant="outline" onClick={onReject} disabled={busy}>
            Reject all
          </Button>
          <Button onClick={onApply} disabled={busy || selectedCount === 0}>
            Apply {selectedCount === total ? 'all' : `${selectedCount} accepted`}
          </Button>
        </div>
      </div>
    </div>
  )
}
```

- [ ] **Step 5: Rewrite `CommandPanel.tsx` (input + status only)**

```tsx
import { useState } from 'react'
import { Button } from '@/components/ui/button'
import {
  Card, CardContent, CardDescription, CardHeader, CardTitle,
} from '@/components/ui/card'
import { Textarea } from '@/components/ui/textarea'
import type { CommandResponse } from '../api/types'

export function CommandPanel({
  cmd,
  busy,
  error,
  onPropose,
}: {
  cmd: CommandResponse | null
  busy: boolean
  error: string | null
  onPropose: (text: string) => void
}) {
  const [text, setText] = useState('')
  const running = cmd?.status === 'running'

  return (
    <Card>
      <CardHeader className="pb-2">
        <CardTitle className="text-base">Edit with a command</CardTitle>
        <CardDescription>
          e.g. “make the introduction shorter” or “add citations to the methods section”.
          Edits never break citations — every change passes the citation guard first.
        </CardDescription>
      </CardHeader>
      <CardContent className="space-y-3 text-sm">
        <Textarea
          value={text}
          onChange={(e) => setText(e.target.value)}
          rows={2}
          placeholder="Describe the edit…"
          disabled={busy || running}
        />
        <Button
          className="w-full"
          onClick={() => {
            onPropose(text.trim())
            setText('')
          }}
          disabled={busy || !text.trim() || running}
        >
          {running ? 'Working…' : 'Propose edit'}
        </Button>
        {error && <p className="text-destructive">{error}</p>}
        {running && <p className="text-muted-foreground">Drafting and validating the change…</p>}
        {cmd?.status === 'failed' && (
          <p className="text-destructive">Command failed: {cmd.error}</p>
        )}
        {cmd?.status === 'applied' && (
          <p className="font-medium text-green-700">
            ✓ Applied
            {cmd.applied_block_ids
              ? ` — ${cmd.applied_block_ids.length} paragraph${
                  cmd.applied_block_ids.length === 1 ? '' : 's'
                }`
              : ''}
            .
          </p>
        )}
        {cmd?.status === 'rejected' && (
          <p className="text-muted-foreground">Change rejected — nothing was modified.</p>
        )}
        {cmd?.status === 'proposed' && (
          <div className="space-y-2">
            <p className="text-muted-foreground">
              Proposed change ({cmd.intent ?? 'edit'}) — {cmd.diff.length} paragraph
              {cmd.diff.length === 1 ? '' : 's'} affected. Review the highlighted paragraphs
              in the paper and apply from the bar at the bottom.
            </p>
            {cmd.warnings.length > 0 && (
              <ul className="list-disc space-y-1 pl-5 text-muted-foreground">
                {cmd.warnings.map((w, i) => (
                  <li key={i}>{w}</li>
                ))}
              </ul>
            )}
            {cmd.diff.length === 0 && (
              <p className="text-muted-foreground">No applicable changes were produced.</p>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  )
}
```

- [ ] **Step 6: Update `ParseView.tsx` to host the hook and render inline**

Apply these changes to the Task-7 version of `ParseView.tsx`:

Imports — replace the `CommandPanel` import block with:

```tsx
import { useCommand } from '../hooks/useCommand'
import { CommandPanel } from './CommandPanel'
import { ProposalBar } from './ProposalBar'
import { ProposedBlock } from './ProposedBlock'
import { ReviewPanel } from './ReviewPanel'
```

Component body — replace the `export function ParseView` opening and the section-blocks loop and the `<aside>`:

```tsx
export function ParseView({ paper, paperId, onApplied }: Props) {
  const { cmd, error, busy, selected, propose, toggle, decide } = useCommand(paperId, onApplied)
  const proposal = cmd?.status === 'proposed' ? cmd : null
  const diffByBlock = new Map((proposal?.diff ?? []).map((d) => [d.block_id, d] as const))

  return (
    <div
      className={`mx-auto grid max-w-7xl gap-6 px-4 py-6 lg:grid-cols-[minmax(0,1fr)_380px] ${
        proposal ? 'pb-24' : ''
      }`}
    >
      <article className="space-y-8 rounded-xl border bg-background p-6 shadow-sm sm:p-8">
        {/* header + abstract unchanged from Task 7 */}

        {paper.sections.map((section) => (
          <section key={section.id} className="space-y-3">
            <h2 className="text-lg font-semibold">
              {section.heading || '(untitled section)'}
            </h2>
            {section.blocks.map((block) => {
              const d = diffByBlock.get(block.id)
              if (d) {
                return (
                  <ProposedBlock
                    key={block.id}
                    diff={d}
                    accepted={selected.has(block.id)}
                    onToggle={() => toggle(block.id)}
                  />
                )
              }
              return (
                <p key={block.id} id={block.id} className="leading-7">
                  {block.runs.map((run, i) =>
                    run.kind === 'text' ? (
                      <span key={i}>{run.text}</span>
                    ) : (
                      <a
                        key={i}
                        className="font-medium text-primary"
                        href={`#${run.reference_ids?.[0] ?? ''}`}
                        title={run.reference_ids?.join(', ')}
                      >
                        {run.label}
                      </a>
                    ),
                  )}
                </p>
              )
            })}
          </section>
        ))}

        {/* references + bibliography sections unchanged from Task 7 */}
      </article>

      <aside className="space-y-4 lg:sticky lg:top-20 lg:max-h-[calc(100vh-6rem)] lg:self-start lg:overflow-y-auto">
        <ReportPanel paper={paper} />
        <CommandPanel cmd={cmd} busy={busy} error={error} onPropose={propose} />
        <ReviewPanel paperId={paperId} />
      </aside>

      {proposal && (
        <ProposalBar
          total={proposal.diff.length}
          selectedCount={proposal.diff.filter((d) => selected.has(d.block_id)).length}
          busy={busy}
          onApply={() => decide('approve')}
          onReject={() => decide('reject')}
        />
      )}
    </div>
  )
}
```

- [ ] **Step 7: Build, lint, manual check**

Run: `cd frontend && npm run build && npm run lint`
Expected: success and clean. Manual (`npm run dev` + backend): propose "make the introduction shorter" → changed paragraphs highlight inline in the body with before/after; toggle one to Skipped; sticky bar reads "N of M changes accepted"; Apply → only accepted paragraphs change; panel shows "✓ Applied — N paragraphs."

- [ ] **Step 8: Commit**

```bash
git add frontend/src
git commit -m "feat(frontend): inline proposal diff, per-block accept, sticky action bar"
```

---

### Task 9: Full gates, compose verification, live e2e, README

**Files:**
- Modify: `README.md` (demo flow + limitations)

- [ ] **Step 1: All gates**

```bash
cd backend && uv run pytest -q && uv run ruff check .
cd ../frontend && npm run build && npm run lint
```
Expected: everything green.

- [ ] **Step 2: Rebuild and start the compose stack**

```bash
cd .. && docker compose up -d --build
```
Wait for grobid healthy, then verify `curl`-free: `cd backend && uv run python -c "import httpx; print(httpx.get('http://localhost:5173/api/health').status_code)"` → 200.

- [ ] **Step 3: Live e2e through http://localhost:5173 (re-upload required — old IRs predate sec-abstract)**

1. Upload the Voulodimos "Deep Learning for Computer Vision" PDF (the paper from the bug report).
2. The paper body shows **Abstract** as its first section.
3. Command **"update the abstract to mention transformers"** → the proposed diff touches ONLY `sec-abstract/p-0`, inline in the body. Approve; verify only the abstract changed.
4. Command **"make the methodology section punchier"** (no such heading) → honest warning ("Couldn't match the command…"), zero edits.
5. Command **"make the introduction shorter"** → toggle one paragraph to Skipped → Apply → only accepted paragraphs change; panel reports the applied count.
6. Export LaTeX (IEEE) → the TensorFlow entry renders as the raw string (`grep -i "tensorflow.org" *.tex` hits inside `thebibliography`; no `. Tensorflow, .` fragment).

- [ ] **Step 4: Update README**

In the Demo flow section: mention the abstract is editable like any section, proposed changes appear inline in the paper with per-paragraph Accept/Skip and a bottom action bar, and approving applies only the accepted subset (skipped changes are discarded). In Known limitations: remove nothing; add "Skipped proposal paragraphs are discarded with the command (no second round on the remainder)".

- [ ] **Step 5: Commit**

```bash
git add README.md
git commit -m "docs: README demo flow + limitations for Plan 5 features"
```

---

## Self-review (done at planning time)

- **Coverage:** issue 1 → Tasks 3+4; issue 2 (proposal UX incl. sticky bar + per-block) → Tasks 5+8; issue 3 (shadcn/Tailwind) → Tasks 6+7; issue 4 (export) → Tasks 1+2. ✓
- **Type consistency:** `IntentClassification.scope` (Task 4) matches the test usage; `applied_block_ids` flows store → record → response → TS type → CommandPanel; `useCommand` return shape matches ParseView destructuring; `ProposedBlock`/`ProposalBar` props match call sites. ✓
- **Known risk:** `npx shadcn init/add` flags can drift across releases — the plan states the intended answers so the implementer can run interactively if `-y` misbehaves. Tailwind preflight makes the app unstyled between Tasks 6 and 7; both tasks are sequential and each still builds.

---

## Outcome (2026-06-11)

All 9 tasks executed subagent-driven (fresh implementer + spec review + code-quality review per task; every review issue fixed and amended before moving on). Final integration review: ✅ READY.

**Commits:** `4d53673..6f54ee1` (9 commits on main). **Gates:** 188 backend tests, ruff clean, frontend build + lint clean.

**Live e2e (Voulodimos 2018 PDF through the compose stack, nginx :5173):**
- Upload → ready in ~32s; 19 sections, 114 refs, 109 resolved; `sections[0].id == "sec-abstract"`, `paper.abstract == ""` (blanked).
- "rewrite the abstract to be more concise" → 1 diff entry, `sec-abstract/p-0` only (~9s) — the original mis-targeting bug is fixed.
- "make the methodology section punchier" (no such heading) → zero edits + honest warning ("Couldn't match the command…").
- "make the introduction shorter" → 3 diff entries; partial approve of `["sec-0/p-1","sec-0/p-2"]` → `applied_block_ids` matches, `sec-0/p-0` untouched, approved blocks changed.
- Export: `\bibitem{ref-4} "TensorFlow, Available online: https://www.tensorflow.org.".` (raw-string fallback); garbage `". Tensorflow, ."` gone; `\begin{abstract}` present, `\section{Abstract}` absent.

**Notable review catches during execution:** scope="section"+null heading would still have widened to whole-paper (guarded + regression test); subset validation failure was FAILING the command (now leaves PROPOSED); INSERT_TEXT ops (block_id=None) could poison the unknown-ids check and applied_block_ids (guarded); webpage re-typing would have mislabeled monogr-only conference papers with page/volume (guard widened); doubled Card paddings from a stale shadcn preset assumption; sticky rail overlapped the proposal bar.

## Tech-debt register (Plan 5)

- `_block_line` in `app/export/latex.py` emits `\cite{}` if an anchor lookup ever misses — unreachable in guarded flows (validate_change blocks orphan CitationNodes) but a silent-invalid-LaTeX path if invariants break.
- Review pipeline now claim-extracts the abstract (`sec-abstract` is a normal section). Legitimate but potentially noisy (uncited-claim findings for summary prose); EXTRACT prompt has no abstract-specific guidance.
- Citation added to the abstract becomes anchor #1 and renumbers the whole bibliography — correct citeproc first-occurrence ordering, documented in `_bibliography_for_all_refs`, but a possible user surprise.
- No dedicated test for the subset-validation-failure-leaves-PROPOSED branch (needs a deliberately violating stored op to construct).
- INSERT_TEXT ops are not subset-addressable (block_id=None) — full approve only; documented in code.
- Skipped proposal paragraphs are discarded with the command (no second round) — README limitation.
- `useCommand.ts` selection-seeding effect carries two narrow eslint suppressions; future edits to its deps need care.
- Two-commit approve (save_ir then mark_applied) — pre-existing Plan 4 item, still open.
- Ops gotchas (dev): `docker compose up -d --build` does not recreate containers on code-only image changes — use `--force-recreate`; one abrupt backend recreate mid-WAL-checkpoint corrupted the dev SQLite (deleted `backend/data/app.db*`, restarted clean).

# Plan 4 — NL Editing, Citation Guard, LaTeX Export, Ship

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Natural-language editing with a mechanical citation-preservation guard (non-negotiable #2), LaTeX export including **every** reference (decided 2026-06-10), and one-command docker-compose ship.

**Architecture:** Edits are typed `EditOp`s built by deterministic builders; Claude drafts text with `[[cit-N]]` placeholder tokens so citations splice back as nodes — the validator then diffs the citation set before/after and rejects silent drops, detachments, and fabricated sources. Commands run as async jobs (mirroring review): classify_intent → fixed per-intent pipeline → proposed ChangeSet + diff → user approves → transactional apply. Export renders the body with `\cite{ref-id}` markers and a `thebibliography` in citeproc order (uncited references appended at the tail, so cited numbering is unchanged).

**Tech Stack:** existing FastAPI/Pydantic/SQLite backend, anthropic SDK, React+TS frontend, docker-compose.

**Conventions (same as Plans 1–3):** backend commands from `/Users/warrenliu/Warren/Github/paper-improvement-agent/backend` with `uv run ...`; pytest asyncio_mode=auto; commit per task on `main`; TDD; surgical changes; never `curl`; StrEnum in code, plain strings on wire.

Current backend test count: **129**. Each task states its expected new total.

---

### Task 1: EditOp + command data models

**Files:**
- Create: `backend/app/edit/__init__.py` (empty)
- Create: `backend/app/edit/models.py`
- Test: `backend/tests/test_edit_models.py`

- [ ] **Step 1: Failing test**

`backend/tests/test_edit_models.py`:

```python
from app.edit.models import AnchorFate, EditOp, EditOpType
from app.external.models import SearchMethod, Work
from app.ir.models import ExternalSource, TextRun


def test_editop_roundtrip_with_nodes_and_work():
    work = Work(
        external_id="W1", source=ExternalSource.OPENALEX, title="T",
        method=SearchMethod.KEYWORD,
    )
    op = EditOp(
        type=EditOpType.REWRITE_BLOCK,
        block_id="sec-1/p-1",
        new_content=[TextRun(text="hello")],
        anchor_map={"cit-1": AnchorFate.KEPT, "cit-2": AnchorFate.REMOVED},
        work=work,
    )
    again = EditOp.model_validate_json(op.model_dump_json())
    assert again == op
    assert again.new_content[0].text == "hello"


def test_editop_defaults():
    op = EditOp(type=EditOpType.ADD_CITATION, block_id="sec-1/p-1")
    assert op.anchor_map == {} and op.new_content is None and op.work is None
```

- [ ] **Step 2: Verify failure** — `uv run pytest tests/test_edit_models.py -v` → ModuleNotFoundError.

- [ ] **Step 3: Implement**

`backend/app/edit/models.py`:

```python
"""Typed edit operations (SYSTEM_DESIGN §4.2).

EditOps are PROPOSED mutations — nothing touches the IR until the
citation-preservation validator passes and the user approves. The anchor_map
is the contract that makes the guard mechanical: every citation in an edited
block must be declared kept (and present in new_content) or removed.
"""

from enum import StrEnum

from pydantic import BaseModel, Field

from app.external.models import Work
from app.ir.models import InlineNode


class EditOpType(StrEnum):
    ADD_CITATION = "add_citation"
    INSERT_TEXT = "insert_text"
    REWRITE_BLOCK = "rewrite_block"
    REMOVE_BLOCK = "remove_block"


class AnchorFate(StrEnum):
    KEPT = "kept"
    REMOVED = "removed"


class EditOp(BaseModel):
    type: EditOpType
    block_id: str | None = None        # target block (rewrite/remove/add_citation)
    section_id: str | None = None      # insert_text target section
    after_block_id: str | None = None  # insert_text position (None = end of section)
    text: str | None = None            # insert_text payload (plain prose)
    new_content: list[InlineNode] | None = None  # rewrite payload, citations already spliced
    anchor_map: dict[str, AnchorFate] = Field(default_factory=dict)
    work: Work | None = None           # add_citation payload — must be a real resolved Work
```

- [ ] **Step 4: Tests pass** — `uv run pytest tests/test_edit_models.py -v`, then full suite (**131**).

- [ ] **Step 5: Commit** — `git add backend/app/edit/ backend/tests/test_edit_models.py && git commit -m "feat: typed EditOp model with anchor_map contract"`

---

### Task 2: apply_ops — deterministic IR mutation

**Files:**
- Create: `backend/app/edit/apply.py`
- Test: `backend/tests/test_apply.py`

- [ ] **Step 1: Failing tests**

`backend/tests/test_apply.py` (the doc helper mirrors `make_doc` from `tests/test_review.py` — copy it locally; it has one section `sec-1`, one block `sec-1/p-1` with TextRun + CitationNode(cit-1→ref-1) + TextRun, one resolved Reference ref-1):

```python
from app.edit.apply import apply_ops
from app.edit.models import AnchorFate, EditOp, EditOpType
from app.external.models import SearchMethod, Work
from app.ir.models import (
    Block, CitationNode, Document, DocumentMetadata, ExternalSource,
    InTextCitation, Reference, Resolution, ResolutionStatus, Section, TextRun,
)


def make_doc():
    return Document(
        metadata=DocumentMetadata(title="P"),
        sections=[Section(id="sec-1", heading="Intro", blocks=[Block(
            id="sec-1/p-1",
            content=[TextRun(text="Cited claim "), CitationNode(citation_id="cit-1"),
                     TextRun(text=". More text.")],
        )])],
        references=[Reference(id="ref-1", raw_string="raw", csl={"title": "T"},
                              resolution=Resolution(status=ResolutionStatus.RESOLVED,
                                                    source=ExternalSource.OPENALEX,
                                                    matched_id="W1", url="https://x/w1",
                                                    match_confidence=0.9))],
        citations=[InTextCitation(id="cit-1", reference_ids=["ref-1"],
                                  block_id="sec-1/p-1", context_sentence="Cited claim")],
    )


def make_work(external_id="W9"):
    return Work(external_id=external_id, source=ExternalSource.OPENALEX,
                title="New source", year=2020, url="https://x/w9",
                csl={"title": "New source"}, method=SearchMethod.KEYWORD)


def test_apply_returns_new_doc_original_untouched():
    doc = make_doc()
    op = EditOp(type=EditOpType.ADD_CITATION, block_id="sec-1/p-1", work=make_work())
    out = apply_ops(doc, [op])
    assert out is not doc
    assert len(doc.references) == 1 and len(out.references) == 2


def test_add_citation_creates_ref_anchor_and_node():
    out = apply_ops(make_doc(), [EditOp(type=EditOpType.ADD_CITATION,
                                        block_id="sec-1/p-1", work=make_work())])
    ref = out.references[-1]
    assert ref.id == "ref-2" and ref.resolution.status == ResolutionStatus.RESOLVED
    assert ref.resolution.matched_id == "W9" and ref.csl == {"title": "New source"}
    cit = out.citations[-1]
    assert cit.id == "cit-2" and cit.reference_ids == ["ref-2"]
    assert out.sections[0].blocks[0].content[-1].citation_id == "cit-2"


def test_add_citation_reuses_existing_reference_for_same_work():
    out = apply_ops(make_doc(), [EditOp(type=EditOpType.ADD_CITATION,
                                        block_id="sec-1/p-1", work=make_work("W1"))])
    assert len(out.references) == 1                      # ref-1 reused
    assert out.citations[-1].reference_ids == ["ref-1"]


def test_rewrite_block_replaces_content_and_drops_removed_anchor():
    op = EditOp(
        type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
        new_content=[TextRun(text="Shorter.")],
        anchor_map={"cit-1": AnchorFate.REMOVED},
    )
    out = apply_ops(make_doc(), [op])
    assert out.sections[0].blocks[0].content == [TextRun(text="Shorter.")]
    assert out.citations == []                           # removed anchor deleted


def test_rewrite_block_kept_anchor_survives():
    op = EditOp(
        type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
        new_content=[TextRun(text="Short "), CitationNode(citation_id="cit-1")],
        anchor_map={"cit-1": AnchorFate.KEPT},
    )
    out = apply_ops(make_doc(), [op])
    assert [c.id for c in out.citations] == ["cit-1"]


def test_insert_text_appends_block_with_citations():
    op = EditOp(type=EditOpType.INSERT_TEXT, section_id="sec-1",
                text="New supported sentence.", work=make_work())
    out = apply_ops(make_doc(), [op])
    blocks = out.sections[0].blocks
    assert blocks[-1].id == "sec-1/p-2"
    kinds = [n.kind for n in blocks[-1].content]
    assert kinds == ["text", "citation"]


def test_remove_block_deletes_block_and_declared_anchors():
    op = EditOp(type=EditOpType.REMOVE_BLOCK, block_id="sec-1/p-1",
                anchor_map={"cit-1": AnchorFate.REMOVED})
    out = apply_ops(make_doc(), [op])
    assert out.sections[0].blocks == [] and out.citations == []


def test_unknown_block_raises():
    import pytest
    with pytest.raises(KeyError):
        apply_ops(make_doc(), [EditOp(type=EditOpType.REMOVE_BLOCK, block_id="nope")])
```

- [ ] **Step 2: Verify failure** — `uv run pytest tests/test_apply.py -v`.

- [ ] **Step 3: Implement**

`backend/app/edit/apply.py`:

```python
"""Apply EditOps to the IR — pure function, returns a new Document.

Used twice: to build the proposed-after document for the diff/validator, and
again at approval time. Splice semantics (SYSTEM_DESIGN §4.4): citations are
nodes, so insert/delete moves nodes — no offset arithmetic anywhere.
"""

import re

from app.edit.models import AnchorFate, EditOp, EditOpType
from app.external.models import Work
from app.ir.models import (
    Block,
    CitationNode,
    Document,
    InTextCitation,
    Reference,
    Resolution,
    ResolutionStatus,
    TextRun,
)


def apply_ops(doc: Document, ops: list[EditOp]) -> Document:
    out = doc.model_copy(deep=True)
    for op in ops:
        _APPLIERS[op.type](out, op)
    return out


def _next_id(prefix: str, existing: list[str]) -> str:
    nums = [int(m.group(1)) for s in existing if (m := re.fullmatch(rf"{prefix}-(\d+)", s))]
    return f"{prefix}-{max(nums, default=0) + 1}"


def _find_block(doc: Document, block_id: str) -> Block:
    for section in doc.sections:
        for block in section.blocks:
            if block.id == block_id:
                return block
    raise KeyError(f"no block {block_id!r}")


def _ensure_reference(doc: Document, work: Work) -> Reference:
    """Reuse the reference already resolved to this work, else mint one from it."""
    for ref in doc.references:
        if ref.resolution.matched_id == work.external_id:
            return ref
    ref = Reference(
        id=_next_id("ref", [r.id for r in doc.references]),
        raw_string=work.title,
        csl=dict(work.csl) or {"title": work.title},
        parse_confidence=1.0,
        resolution=Resolution(
            status=ResolutionStatus.RESOLVED,
            source=work.source,
            matched_id=work.external_id,
            url=work.url,
            match_confidence=1.0,
        ),
    )
    doc.references.append(ref)
    return ref


def _new_anchor(doc: Document, ref: Reference, block_id: str, context: str) -> InTextCitation:
    anchor = InTextCitation(
        id=_next_id("cit", [c.id for c in doc.citations]),
        reference_ids=[ref.id],
        block_id=block_id,
        context_sentence=context,
    )
    doc.citations.append(anchor)
    return anchor


def _apply_add_citation(doc: Document, op: EditOp) -> None:
    block = _find_block(doc, op.block_id)
    ref = _ensure_reference(doc, op.work)
    context = "".join(n.text for n in block.content if n.kind == "text")[:200]
    anchor = _new_anchor(doc, ref, block.id, context)
    block.content.append(CitationNode(citation_id=anchor.id))


def _apply_insert_text(doc: Document, op: EditOp) -> None:
    section = next((s for s in doc.sections if s.id == op.section_id), None)
    if section is None:
        raise KeyError(f"no section {op.section_id!r}")
    block_id = _next_id(
        f"{section.id}/p".replace("/p", "") + "/p",
        [b.id for b in section.blocks],
    ) if False else _next_block_id(section)
    block = Block(id=block_id, content=[TextRun(text=op.text or "")])
    if op.work is not None:
        ref = _ensure_reference(doc, op.work)
        anchor = _new_anchor(doc, ref, block_id, (op.text or "")[:200])
        block.content.append(CitationNode(citation_id=anchor.id))
    index = len(section.blocks)
    if op.after_block_id is not None:
        index = next(
            (i + 1 for i, b in enumerate(section.blocks) if b.id == op.after_block_id), index
        )
    section.blocks.insert(index, block)


def _next_block_id(section) -> str:
    nums = [
        int(m.group(1))
        for b in section.blocks
        if (m := re.search(r"/p-(\d+)$", b.id))
    ]
    return f"{section.id}/p-{max(nums, default=0) + 1}"


def _apply_rewrite_block(doc: Document, op: EditOp) -> None:
    block = _find_block(doc, op.block_id)
    block.content = list(op.new_content or [])
    removed = {cid for cid, fate in op.anchor_map.items() if fate == AnchorFate.REMOVED}
    doc.citations = [c for c in doc.citations if c.id not in removed]


def _apply_remove_block(doc: Document, op: EditOp) -> None:
    for section in doc.sections:
        for i, block in enumerate(section.blocks):
            if block.id == op.block_id:
                section.blocks.pop(i)
                removed = {
                    cid for cid, fate in op.anchor_map.items() if fate == AnchorFate.REMOVED
                }
                doc.citations = [c for c in doc.citations if c.id not in removed]
                return
    raise KeyError(f"no block {op.block_id!r}")


_APPLIERS = {
    EditOpType.ADD_CITATION: _apply_add_citation,
    EditOpType.INSERT_TEXT: _apply_insert_text,
    EditOpType.REWRITE_BLOCK: _apply_rewrite_block,
    EditOpType.REMOVE_BLOCK: _apply_remove_block,
}
```

NOTE for the `_apply_insert_text` block-id line: the plan shows a leftover experimental ternary — implement it simply as `block_id = _next_block_id(section)`. Do not copy the `if False else` artifact; just call `_next_block_id(section)`.

- [ ] **Step 4: Tests pass** — `uv run pytest tests/test_apply.py -v`, full suite (**139**).

- [ ] **Step 5: Commit** — `git add backend/app/edit/apply.py backend/tests/test_apply.py && git commit -m "feat: deterministic EditOp application over the IR"`

---

### Task 3: Citation-preservation validator — the crown-jewel TDD suite

**Files:**
- Create: `backend/app/edit/validate.py`
- Test: `backend/tests/test_citation_guard.py`

- [ ] **Step 1: Failing tests** (this suite IS the non-negotiable; write all of it first)

`backend/tests/test_citation_guard.py` (reuse `make_doc`/`make_work` by copying from `tests/test_apply.py`):

```python
from app.edit.apply import apply_ops
from app.edit.models import AnchorFate, EditOp, EditOpType
from app.edit.validate import validate_change
from app.ir.models import CitationNode, Reference, Resolution, ResolutionStatus, TextRun
# ... copy make_doc/make_work helpers from tests/test_apply.py ...


def run(doc, ops):
    after = apply_ops(doc, ops)
    return validate_change(doc, after, ops)


def test_valid_add_citation_accepted():
    assert run(make_doc(), [EditOp(type=EditOpType.ADD_CITATION,
                                   block_id="sec-1/p-1", work=make_work())]) == []


def test_silent_drop_rejected():
    # rewrite that loses cit-1 without declaring it removed
    op = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                new_content=[TextRun(text="gone")], anchor_map={})
    violations = run(make_doc(), [op])
    assert any("cit-1" in v and "drop" in v.lower() for v in violations)


def test_declared_removal_accepted():
    op = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                new_content=[TextRun(text="gone")],
                anchor_map={"cit-1": AnchorFate.REMOVED})
    assert run(make_doc(), [op]) == []


def test_kept_but_missing_from_content_rejected():
    # anchor_map says kept, but the node isn't in new_content -> detachment
    op = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                new_content=[TextRun(text="text only")],
                anchor_map={"cit-1": AnchorFate.KEPT})
    violations = run(make_doc(), [op])
    assert violations != []


def test_fabricated_source_rejected():
    # a rewrite that smuggles in a citation to a reference that doesn't exist
    op = EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                new_content=[TextRun(text="x "), CitationNode(citation_id="cit-1"),
                             CitationNode(citation_id="cit-99")],
                anchor_map={"cit-1": AnchorFate.KEPT})
    violations = run(make_doc(), [op])
    assert any("cit-99" in v for v in violations)


def test_added_citation_to_unresolved_reference_rejected():
    doc = make_doc()
    doc.references.append(Reference(id="ref-9", raw_string="mystery", csl={},
                                    resolution=Resolution(status=ResolutionStatus.UNRESOLVED)))
    after = apply_ops(doc, [])
    # simulate a hand-built op wiring a new anchor to the unresolved ref
    from app.ir.models import InTextCitation
    after.citations.append(InTextCitation(id="cit-2", reference_ids=["ref-9"],
                                          block_id="sec-1/p-1", context_sentence="x"))
    after.sections[0].blocks[0].content.append(CitationNode(citation_id="cit-2"))
    violations = validate_change(doc, after, [])
    assert any("ref-9" in v and "resolved" in v.lower() for v in violations)


def test_remove_block_with_declared_anchors_accepted():
    op = EditOp(type=EditOpType.REMOVE_BLOCK, block_id="sec-1/p-1",
                anchor_map={"cit-1": AnchorFate.REMOVED})
    assert run(make_doc(), [op]) == []


def test_remove_block_without_declaration_rejected():
    op = EditOp(type=EditOpType.REMOVE_BLOCK, block_id="sec-1/p-1", anchor_map={})
    assert run(make_doc(), [op]) != []


def test_valid_splice_insert_accepted():
    op = EditOp(type=EditOpType.INSERT_TEXT, section_id="sec-1",
                text="New sentence.", work=make_work())
    assert run(make_doc(), [op]) == []
```

- [ ] **Step 2: Verify failure** — `uv run pytest tests/test_citation_guard.py -v`.

- [ ] **Step 3: Implement**

`backend/app/edit/validate.py`:

```python
"""Citation-preservation validator (SYSTEM_DESIGN §5) — non-negotiable #2.

Diffs the citation set before/after a proposed change and enforces:
1. No citation disappears unless its op declared it removed.
2. Every surviving citation is still attached (a CitationNode in some block,
   an anchor in the registry, references that exist).
3. Every ADDED citation points at a reference resolved to a real external
   record — fabricated sources are structurally impossible to sneak in.
4. The resulting document passes the IR consistency validator.

Deterministic code, no LLM anywhere near it.
"""

from app.edit.models import AnchorFate, EditOp
from app.ir.models import Document, ResolutionStatus
from app.ir.validate import validate_document


def _node_locations(doc: Document) -> dict[str, str]:
    """citation_id -> block_id for every CitationNode actually in the body."""
    out: dict[str, str] = {}
    for section in doc.sections:
        for block in section.blocks:
            for node in block.content:
                if node.kind == "citation":
                    out[node.citation_id] = block.id
    return out


def validate_change(before: Document, after: Document, ops: list[EditOp]) -> list[str]:
    violations: list[str] = []
    declared_removed = {
        cid for op in ops for cid, fate in op.anchor_map.items() if fate == AnchorFate.REMOVED
    }
    before_nodes = _node_locations(before)
    after_nodes = _node_locations(after)
    after_refs = {r.id: r for r in after.references}
    after_anchors = {c.id: c for c in after.citations}

    # 1. no silent drops
    for cid in before_nodes:
        if cid not in after_nodes and cid not in declared_removed:
            violations.append(f"citation {cid} was dropped without being declared removed")

    # 2. declared-removed must actually be gone (an op that lies is also a bug)
    for cid in declared_removed:
        if cid in after_nodes:
            violations.append(f"citation {cid} declared removed but still present")

    # 3. every node in the body has a registry anchor; every anchor's refs exist
    for cid, block_id in after_nodes.items():
        anchor = after_anchors.get(cid)
        if anchor is None:
            violations.append(f"citation node {cid} in {block_id} has no registry anchor")
            continue
        for rid in anchor.reference_ids:
            if rid not in after_refs:
                violations.append(f"citation {cid} points at missing reference {rid}")

    # 4. added citations must be grounded in a RESOLVED reference
    for cid in after_nodes:
        if cid in before_nodes:
            continue
        anchor = after_anchors.get(cid)
        if anchor is None:
            continue  # already reported above
        for rid in anchor.reference_ids:
            ref = after_refs.get(rid)
            if ref is not None and ref.resolution.status != ResolutionStatus.RESOLVED:
                violations.append(
                    f"added citation {cid} points at {rid}, which is not resolved to a "
                    "real external record — rejected as potentially fabricated"
                )

    # 5. whole-document consistency
    violations.extend(validate_document(after))
    return violations
```

Check `app/ir/validate.py` first: `validate_document(doc)` returns a list of violation strings — if its signature differs, adapt the call (it must contribute to the returned list).

- [ ] **Step 4: Tests pass** — `uv run pytest tests/test_citation_guard.py -v`, full suite (**148**).

- [ ] **Step 5: Commit** — `git add backend/app/edit/validate.py backend/tests/test_citation_guard.py && git commit -m "feat: citation-preservation validator — silent drops, detachment, fabricated sources"`

---

### Task 4: classify_intent + draft_rewrite LLM steps

**Files:**
- Modify: `backend/app/agent/models.py` (two models)
- Modify: `backend/app/agent/steps.py` (two steps + prompts; extend ReviewSteps? No — separate `CommandSteps`)
- Test: `backend/tests/test_command_steps.py`

- [ ] **Step 1: Failing tests**

`backend/tests/test_command_steps.py` (reuse the `FakeClaude` pattern from `tests/test_steps.py` — copy the small class):

```python
from app.agent.models import AnchorFateMap, IntentClassification, RewriteDraft
from app.agent.steps import classify_intent, command_steps, draft_rewrite
# ... copy FakeClaude from tests/test_steps.py ...


async def test_classify_intent_prompt_carries_command_and_headings():
    expected = IntentClassification(intent="shorten", section_heading="Introduction")
    claude = FakeClaude([expected])
    out = await classify_intent(claude, "make the intro shorter", ["Introduction", "Methods"])
    assert out == expected
    call = claude.calls[0]
    assert "make the intro shorter" in call["user"]
    assert "Introduction" in call["user"] and "Methods" in call["user"]
    assert call["output_model"] is IntentClassification


async def test_draft_rewrite_prompt_has_tokens_and_rules():
    expected = RewriteDraft(new_text="Short. [[cit-1]]", anchor_map={"cit-1": "kept"})
    claude = FakeClaude([expected])
    out = await draft_rewrite(
        claude, "Long sentence [[cit-1]] more words.", "shorten this", ["cit-1"]
    )
    assert out.anchor_map == {"cit-1": "kept"}
    call = claude.calls[0]
    assert "[[cit-1]]" in call["user"]
    assert "shorten this" in call["user"]
    assert "token" in call["system"].lower()  # the keep-tokens-verbatim rule is stated


def test_command_steps_binds_client():
    steps = command_steps(FakeClaude([]))
    assert callable(steps.classify_intent) and callable(steps.draft_rewrite)
```

- [ ] **Step 2: Verify failure.**

- [ ] **Step 3: Implement**

Add to `backend/app/agent/models.py`:

```python
from typing import Literal  # add to imports if absent


AnchorFateMap = dict[str, Literal["kept", "removed"]]


class IntentClassification(BaseModel):
    intent: Literal["shorten", "add_citations", "rewrite"]
    section_heading: str | None = None  # None = whole paper
    instruction: str = ""               # normalized instruction for rewrite intent


class RewriteDraft(BaseModel):
    new_text: str
    anchor_map: AnchorFateMap = Field(default_factory=dict)
```

Add to `backend/app/agent/steps.py`:

```python
CLASSIFY_SYSTEM = """You route a user's natural-language command about their research paper
to one fixed pipeline. Intents:
- shorten: the user wants existing prose shorter/tightened
- add_citations: the user wants supporting citations added to existing claims
- rewrite: any other prose-editing instruction (rephrase, clarify, expand, fix tone)
If the command names a section, set section_heading to the EXACT heading from the provided
list (copy it verbatim); otherwise null. For rewrite, put the user's instruction in
'instruction'. You only classify — you never execute anything."""

REWRITE_SYSTEM = """You rewrite one paragraph of a research paper per the instruction.
Citation markers appear as [[cit-N]] tokens. Rules:
- Keep every [[cit-N]] token VERBATIM in your rewritten text, attached to the claim it
  supports, unless the instruction forces removing that claim entirely.
- anchor_map must list EVERY token from the input: "kept" if it appears in new_text,
  "removed" only if you removed the claim it supported.
- Never invent new citation tokens. Never alter token spelling.
- Keep the author's voice; change only what the instruction requires."""


async def classify_intent(
    claude, command: str, section_headings: list[str]
) -> IntentClassification:
    headings = "\n".join(f"- {h}" for h in section_headings if h)
    user = f"Command: {command}\n\nSection headings:\n{headings}"
    return await claude.complete_json(
        system=CLASSIFY_SYSTEM, user=user, output_model=IntentClassification
    )


async def draft_rewrite(
    claude, block_text: str, instruction: str, citation_ids: list[str]
) -> RewriteDraft:
    user = (
        f"Instruction: {instruction}\n\n"
        f"Citation tokens present: {', '.join(f'[[{c}]]' for c in citation_ids) or '(none)'}\n\n"
        f"Paragraph:\n{block_text}"
    )
    return await claude.complete_json(
        system=REWRITE_SYSTEM, user=user, output_model=RewriteDraft
    )


@dataclass
class CommandSteps:
    """LLM steps for the command pipelines — injected, fakeable."""

    classify_intent: Callable[..., Awaitable[IntentClassification]]
    draft_rewrite: Callable[..., Awaitable[RewriteDraft]]
    # reuse the review steps for add_citations claim work
    extract_claims: Callable[..., Awaitable[list[Claim]]]
    assess_relevance: Callable[..., Awaitable[RelevanceAssessment]]


def command_steps(claude) -> CommandSteps:
    return CommandSteps(
        classify_intent=partial(classify_intent, claude),
        draft_rewrite=partial(draft_rewrite, claude),
        extract_claims=partial(extract_claims, claude),
        assess_relevance=partial(assess_relevance, claude),
    )
```

(Update the `from app.agent.models import ...` line for the new names.)

- [ ] **Step 4: Tests pass** — full suite (**151**).

- [ ] **Step 5: Commit** — `git add backend/app/agent/ backend/tests/test_command_steps.py && git commit -m "feat: classify_intent and draft_rewrite LLM steps"`

---

### Task 5: Command pipelines with bounded guard retry

**Files:**
- Create: `backend/app/agent/commands.py`
- Test: `backend/tests/test_commands.py`

- [ ] **Step 1: Failing tests**

`backend/tests/test_commands.py` (copy `make_doc`/`make_work` from `tests/test_apply.py`; build fake `CommandSteps` inline):

```python
from app.agent.commands import CommandProposal, run_command
from app.agent.models import (
    Claim, IntentClassification, RelevanceAssessment, RewriteDraft,
)
from app.agent.steps import CommandSteps
from app.edit.models import EditOpType
# ... make_doc / make_work helpers ...


class FakeSearch:
    def __init__(self, works):
        self.works = works

    async def search(self, query, **kw):
        return self.works


def steps_for(intent, *, drafts=None, claims=None, ranked=None):
    drafts = list(drafts or [])

    async def _classify(command, headings):
        return intent

    async def _draft(block_text, instruction, citation_ids):
        return drafts.pop(0)

    async def _extract(heading, blocks):
        return claims or []

    async def _assess(claim_text, works):
        return RelevanceAssessment(
            ranked_external_ids=ranked if ranked is not None else [works[0].external_id],
            rationale="fits",
        )

    return CommandSteps(classify_intent=_classify, draft_rewrite=_draft,
                        extract_claims=_extract, assess_relevance=_assess)


async def test_shorten_produces_validated_rewrite_ops():
    doc = make_doc()
    steps = steps_for(
        IntentClassification(intent="shorten"),
        drafts=[RewriteDraft(new_text="Short. [[cit-1]]", anchor_map={"cit-1": "kept"})],
    )
    proposal = await run_command(doc, "shorten it", steps=steps,
                                 openalex=FakeSearch([]), s2=FakeSearch([]))
    assert proposal.intent == "shorten"
    [op] = proposal.ops
    assert op.type == EditOpType.REWRITE_BLOCK
    assert any(n.kind == "citation" and n.citation_id == "cit-1" for n in op.new_content)
    assert proposal.violations == []


async def test_guard_violation_retries_then_skips_with_warning():
    doc = make_doc()
    bad = RewriteDraft(new_text="dropped everything", anchor_map={})  # silent drop
    steps = steps_for(IntentClassification(intent="shorten"), drafts=[bad, bad, bad])
    proposal = await run_command(doc, "shorten it", steps=steps,
                                 openalex=FakeSearch([]), s2=FakeSearch([]))
    assert proposal.ops == []
    assert any("sec-1/p-1" in w for w in proposal.warnings)


async def test_add_citations_builds_add_ops_from_real_search_results():
    doc = make_doc()
    claim = Claim(block_id="sec-1/p-1", text="Uncited claim", has_citation=False)
    steps = steps_for(IntentClassification(intent="add_citations"), claims=[claim])
    proposal = await run_command(doc, "add citations", steps=steps,
                                 openalex=FakeSearch([make_work("W9")]), s2=FakeSearch([]))
    [op] = proposal.ops
    assert op.type == EditOpType.ADD_CITATION and op.work.external_id == "W9"


async def test_add_citations_no_results_warns_instead_of_inventing():
    doc = make_doc()
    claim = Claim(block_id="sec-1/p-1", text="Uncited claim", has_citation=False)
    steps = steps_for(IntentClassification(intent="add_citations"), claims=[claim])
    proposal = await run_command(doc, "add citations", steps=steps,
                                 openalex=FakeSearch([]), s2=FakeSearch([]))
    assert proposal.ops == []
    assert any("no source" in w.lower() for w in proposal.warnings)


async def test_scope_limits_to_named_section():
    doc = make_doc()
    doc.sections[0].heading = "Introduction"
    steps = steps_for(
        IntentClassification(intent="shorten", section_heading="Conclusion"),
        drafts=[],
    )
    proposal = await run_command(doc, "shorten the conclusion", steps=steps,
                                 openalex=FakeSearch([]), s2=FakeSearch([]))
    assert proposal.ops == [] and any("conclusion" in w.lower() for w in proposal.warnings)
```

- [ ] **Step 2: Verify failure.**

- [ ] **Step 3: Implement**

`backend/app/agent/commands.py`:

```python
"""Command pipelines: classify once, then a fixed deterministic flow per intent.

Guard discipline (SYSTEM_DESIGN §4.3): every candidate op is applied to a
scratch copy and run through validate_change; a violation triggers a coded
retry (<= GUARD_RETRIES) with the violations quoted back to the draft step,
then the block is skipped with an honest warning. A violating edit is never
proposed to the user.
"""

import logging
import re

from pydantic import BaseModel, Field

from app.agent.steps import CommandSteps
from app.edit.apply import apply_ops
from app.edit.models import AnchorFate, EditOp, EditOpType
from app.edit.validate import validate_change
from app.ir.models import Block, CitationNode, Document, InTextCitation, TextRun

logger = logging.getLogger(__name__)

GUARD_RETRIES = 2
MAX_BLOCKS_PER_COMMAND = 12
MAX_ADDED_CITATIONS = 8
SEARCH_LIMIT = 5
TOKEN_RE = re.compile(r"\[\[(cit-\d+)\]\]")


class CommandProposal(BaseModel):
    intent: str
    ops: list[EditOp] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    violations: list[str] = Field(default_factory=list)  # only set on internal errors


def block_to_tokens(block: Block) -> str:
    """Inline nodes -> prose with [[cit-N]] placeholder tokens."""
    parts = []
    for node in block.content:
        if node.kind == "text":
            parts.append(node.text)
        else:
            parts.append(f"[[{node.citation_id}]]")
    return "".join(parts)


def tokens_to_nodes(text: str) -> list:
    """Prose with [[cit-N]] tokens -> inline nodes (citations spliced back)."""
    nodes = []
    pos = 0
    for m in TOKEN_RE.finditer(text):
        if m.start() > pos:
            nodes.append(TextRun(text=text[pos : m.start()]))
        nodes.append(CitationNode(citation_id=m.group(1)))
        pos = m.end()
    if pos < len(text):
        nodes.append(TextRun(text=text[pos:]))
    return nodes


def _scope_sections(doc: Document, heading: str | None) -> list:
    if not heading:
        return doc.sections
    return [s for s in doc.sections if s.heading.strip().lower() == heading.strip().lower()]


async def run_command(
    doc: Document,
    command: str,
    *,
    steps: CommandSteps,
    openalex,
    s2,
) -> CommandProposal:
    classification = await steps.classify_intent(
        command, [s.heading for s in doc.sections]
    )
    sections = _scope_sections(doc, classification.section_heading)
    if not sections:
        return CommandProposal(
            intent=classification.intent,
            warnings=[
                f"No section matching {classification.section_heading!r} — nothing changed."
            ],
        )
    if classification.intent in ("shorten", "rewrite"):
        instruction = (
            "Shorten this paragraph; keep the meaning and every cited claim."
            if classification.intent == "shorten"
            else classification.instruction or command
        )
        return await _rewrite_pipeline(doc, sections, instruction, classification.intent, steps)
    return await _add_citations_pipeline(doc, sections, classification.intent, steps, openalex, s2)


async def _rewrite_pipeline(doc, sections, instruction, intent, steps) -> CommandProposal:
    ops: list[EditOp] = []
    warnings: list[str] = []
    blocks = [b for s in sections for b in s.blocks if b.content]
    if len(blocks) > MAX_BLOCKS_PER_COMMAND:
        warnings.append(
            f"Command touches {len(blocks)} paragraphs; only the first "
            f"{MAX_BLOCKS_PER_COMMAND} were edited (cost bound)."
        )
        blocks = blocks[:MAX_BLOCKS_PER_COMMAND]
    for block in blocks:
        citation_ids = [n.citation_id for n in block.content if n.kind == "citation"]
        feedback = ""
        op = None
        for _ in range(GUARD_RETRIES + 1):
            draft = await steps.draft_rewrite(
                block_to_tokens(block), (instruction + feedback).strip(), citation_ids
            )
            candidate = EditOp(
                type=EditOpType.REWRITE_BLOCK,
                block_id=block.id,
                new_content=tokens_to_nodes(draft.new_text),
                anchor_map={k: AnchorFate(v) for k, v in draft.anchor_map.items()},
            )
            violations = validate_change(doc, apply_ops(doc, [candidate]), [candidate])
            if not violations:
                op = candidate
                break
            feedback = " The previous attempt was rejected: " + "; ".join(violations)
        if op is not None:
            ops.append(op)
        else:
            warnings.append(
                f"Paragraph {block.id} could not be rewritten without breaking its "
                "citations after retries — left unchanged."
            )
    return CommandProposal(intent=intent, ops=ops, warnings=warnings)


async def _add_citations_pipeline(doc, sections, intent, steps, openalex, s2) -> CommandProposal:
    from app.agent.review import _block_text  # same [cites: ...] rendering as review

    anchors = {c.id: c for c in doc.citations}
    ops: list[EditOp] = []
    warnings: list[str] = []
    for section in sections:
        blocks = [(b.id, _block_text(b, anchors)) for b in section.blocks if b.content]
        if not blocks:
            continue
        claims = await steps.extract_claims(section.heading, blocks)
        for claim in claims:
            if claim.has_citation or len(ops) >= MAX_ADDED_CITATIONS:
                continue
            works = await openalex.search(claim.text[:300], per_page=SEARCH_LIMIT)
            if not works:
                works = await s2.search(claim.text[:300], limit=SEARCH_LIMIT)
            if not works:
                warnings.append(
                    f"No source found for: “{claim.text[:80]}” — no citation added "
                    "(never fabricated)."
                )
                continue
            assessment = await steps.assess_relevance(claim.text, works)
            by_id = {w.external_id: w for w in works}
            chosen = next(
                (by_id[i] for i in assessment.ranked_external_ids if i in by_id), None
            )
            if chosen is None:
                warnings.append(
                    f"Search results judged irrelevant for: “{claim.text[:80]}” — skipped."
                )
                continue
            ops.append(
                EditOp(type=EditOpType.ADD_CITATION, block_id=claim.block_id, work=chosen)
            )
    # final whole-set guard
    if ops:
        violations = validate_change(doc, apply_ops(doc, ops), ops)
        if violations:
            return CommandProposal(intent=intent, ops=[], warnings=warnings,
                                   violations=violations)
    return CommandProposal(intent=intent, ops=ops, warnings=warnings)
```

- [ ] **Step 4: Tests pass** — full suite (**157**).

- [ ] **Step 5: Commit** — `git add backend/app/agent/commands.py backend/tests/test_commands.py && git commit -m "feat: command pipelines with bounded citation-guard retry"`

---

### Task 6: Command store + diff view model

**Files:**
- Modify: `backend/app/store/db.py` (commands table)
- Create: `backend/app/store/commands.py`
- Create: `backend/app/api/diffvm.py`
- Test: `backend/tests/test_command_store.py`, `backend/tests/test_diffvm.py`

- [ ] **Step 1: Failing tests**

`backend/tests/test_command_store.py` (mirror `tests/test_reviews_store.py` shape):

```python
from app.edit.models import EditOp, EditOpType
from app.store.commands import CommandRecord, CommandStatus, CommandStore
from app.store.db import connect


def make_store(tmp_path):
    return CommandStore(connect(str(tmp_path / "t.db")))


def test_create_and_latest(tmp_path):
    store = make_store(tmp_path)
    store.create("c1", "p1", "shorten it")
    rec = store.latest("p1")
    assert rec.id == "c1" and rec.status == CommandStatus.RUNNING
    assert store.latest("nope") is None


def test_save_proposal_roundtrip(tmp_path):
    store = make_store(tmp_path)
    store.create("c1", "p1", "shorten it")
    ops = [EditOp(type=EditOpType.REMOVE_BLOCK, block_id="sec-1/p-1")]
    store.save_proposal("c1", intent="shorten", ops=ops,
                        diff=[{"block_id": "sec-1/p-1"}], warnings=["w"])
    rec = store.latest("p1")
    assert rec.status == CommandStatus.PROPOSED
    assert rec.ops[0].type == EditOpType.REMOVE_BLOCK
    assert rec.diff == [{"block_id": "sec-1/p-1"}] and rec.warnings == ["w"]


def test_status_transitions_and_get(tmp_path):
    store = make_store(tmp_path)
    store.create("c1", "p1", "x")
    store.set_status("c1", CommandStatus.FAILED, error="boom")
    rec = store.get("c1")
    assert rec.status == CommandStatus.FAILED and rec.error == "boom"
    import pytest
    with pytest.raises(KeyError):
        store.set_status("nope", CommandStatus.APPLIED)
```

`backend/tests/test_diffvm.py` (copy `make_doc`/`make_work` from `tests/test_apply.py`):

```python
from app.api.diffvm import build_diff
from app.edit.apply import apply_ops
from app.edit.models import AnchorFate, EditOp, EditOpType
from app.ir.models import CitationNode, TextRun
# ... make_doc / make_work helpers ...


def test_diff_for_rewrite_shows_before_after_and_citation_changes():
    doc = make_doc()
    ops = [EditOp(type=EditOpType.REWRITE_BLOCK, block_id="sec-1/p-1",
                  new_content=[TextRun(text="Short.")],
                  anchor_map={"cit-1": AnchorFate.REMOVED})]
    after = apply_ops(doc, ops)
    diff = build_diff(doc, after, ops, style="ieee")
    [d] = diff
    assert d["block_id"] == "sec-1/p-1"
    assert "Cited claim" in d["before_text"] and d["after_text"] == "Short."
    assert d["citations_removed"] and not d["citations_added"]


def test_diff_for_add_citation_lists_added_source():
    doc = make_doc()
    ops = [EditOp(type=EditOpType.ADD_CITATION, block_id="sec-1/p-1", work=make_work())]
    after = apply_ops(doc, ops)
    diff = build_diff(doc, after, ops, style="ieee")
    [d] = diff
    assert any("New source" in s for s in d["citations_added"])
```

- [ ] **Step 2: Verify failure.**

- [ ] **Step 3: Implement — table + store**

`SCHEMA` addition in `backend/app/store/db.py`:

```sql
CREATE TABLE IF NOT EXISTS commands (
    id         TEXT PRIMARY KEY,
    paper_id   TEXT NOT NULL,
    command    TEXT NOT NULL,
    intent     TEXT,
    status     TEXT NOT NULL,
    error      TEXT,
    ops        TEXT,
    diff       TEXT,
    warnings   TEXT,
    created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
```

`backend/app/store/commands.py`:

```python
"""Command jobs: one row per NL command; ops/diff stored as JSON until applied."""

import json
import sqlite3
from enum import StrEnum

from pydantic import BaseModel, Field

from app.edit.models import EditOp


class CommandStatus(StrEnum):
    RUNNING = "running"
    PROPOSED = "proposed"
    APPLIED = "applied"
    REJECTED = "rejected"
    FAILED = "failed"


class CommandRecord(BaseModel):
    id: str
    paper_id: str
    command: str
    intent: str | None = None
    status: CommandStatus
    error: str | None = None
    ops: list[EditOp] = Field(default_factory=list)
    diff: list[dict] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CommandStore:
    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    def create(self, command_id: str, paper_id: str, command: str) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO commands (id, paper_id, command, status) VALUES (?, ?, ?, ?)",
                (command_id, paper_id, command, CommandStatus.RUNNING),
            )

    def save_proposal(
        self, command_id: str, *, intent: str, ops: list[EditOp],
        diff: list[dict], warnings: list[str],
    ) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE commands SET intent = ?, ops = ?, diff = ?, warnings = ?, "
                "status = ? WHERE id = ?",
                (
                    intent,
                    json.dumps([op.model_dump(mode="json") for op in ops]),
                    json.dumps(diff),
                    json.dumps(warnings),
                    CommandStatus.PROPOSED,
                    command_id,
                ),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"save_proposal: no command with id {command_id!r}")

    def set_status(
        self, command_id: str, status: CommandStatus, error: str | None = None
    ) -> None:
        with self._conn:
            cursor = self._conn.execute(
                "UPDATE commands SET status = ?, error = ? WHERE id = ?",
                (status, error, command_id),
            )
        if cursor.rowcount == 0:
            raise KeyError(f"set_status: no command with id {command_id!r}")

    def get(self, command_id: str) -> CommandRecord | None:
        row = self._conn.execute(
            f"SELECT {_COLS} FROM commands WHERE id = ?", (command_id,)
        ).fetchone()
        return _to_record(row)

    def latest(self, paper_id: str) -> CommandRecord | None:
        row = self._conn.execute(
            f"SELECT {_COLS} FROM commands WHERE paper_id = ? ORDER BY rowid DESC LIMIT 1",
            (paper_id,),
        ).fetchone()
        return _to_record(row)


_COLS = "id, paper_id, command, intent, status, error, ops, diff, warnings"


def _to_record(row) -> CommandRecord | None:
    if row is None:
        return None
    return CommandRecord(
        id=row[0], paper_id=row[1], command=row[2], intent=row[3], status=row[4],
        error=row[5],
        ops=[EditOp.model_validate(o) for o in json.loads(row[6] or "[]")],
        diff=json.loads(row[7] or "[]"),
        warnings=json.loads(row[8] or "[]"),
    )
```

- [ ] **Step 4: Implement — diff view model**

`backend/app/api/diffvm.py`:

```python
"""Diff view model: per-affected-block before/after text with citation labels
inline, plus the citation-set diff (SYSTEM_DESIGN §4.5). Built fresh from the
two documents — never stored pre-rendered."""

from app.edit.models import EditOp
from app.ir.models import Document
from app.references.render import render_document


def _block_text_with_labels(doc: Document, block_id: str, labels: dict[str, str]) -> str:
    for section in doc.sections:
        for block in section.blocks:
            if block.id != block_id:
                continue
            parts = []
            for node in block.content:
                if node.kind == "text":
                    parts.append(node.text)
                else:
                    parts.append(labels.get(node.citation_id, "[?]"))
            return "".join(parts)
    return ""


def _citation_labels(doc: Document, block_id: str) -> dict[str, str]:
    """citation_id -> 'Title (year)' for citations in this block."""
    refs = {r.id: r for r in doc.references}
    out = {}
    for anchor in doc.citations:
        if anchor.block_id != block_id:
            continue
        names = []
        for rid in anchor.reference_ids:
            ref = refs.get(rid)
            if ref is None:
                continue
            title = ref.csl.get("title") or ref.raw_string
            names.append(title[:80])
        out[anchor.id] = "; ".join(names)
    return out


def build_diff(
    before: Document, after: Document, ops: list[EditOp], style: str
) -> list[dict]:
    before_render = render_document(before, style)
    after_render = render_document(after, style)
    diff = []
    seen: set[str] = set()
    for op in ops:
        block_id = op.block_id or ""
        if op.type == "insert_text":
            # inserted blocks get ids at apply time; show them as additions on the section
            new_ids = {b.id for s in after.sections for b in s.blocks} - {
                b.id for s in before.sections for b in s.blocks
            }
            for nid in sorted(new_ids):
                diff.append({
                    "block_id": nid,
                    "before_text": "",
                    "after_text": _block_text_with_labels(after, nid, after_render.labels),
                    "citations_added": list(_citation_labels(after, nid).values()),
                    "citations_removed": [],
                })
            continue
        if block_id in seen:
            continue
        seen.add(block_id)
        before_cits = _citation_labels(before, block_id)
        after_cits = _citation_labels(after, block_id)
        diff.append({
            "block_id": block_id,
            "before_text": _block_text_with_labels(before, block_id, before_render.labels),
            "after_text": _block_text_with_labels(after, block_id, after_render.labels),
            "citations_added": [v for k, v in after_cits.items() if k not in before_cits],
            "citations_removed": [v for k, v in before_cits.items() if k not in after_cits],
        })
    return diff
```

- [ ] **Step 5: Tests pass** — full suite (**162**).

- [ ] **Step 6: Commit** — `git add backend/app/store/ backend/app/api/diffvm.py backend/tests/test_command_store.py backend/tests/test_diffvm.py && git commit -m "feat: command store and diff view model"`

---

### Task 7: Command API — propose, poll, approve, reject

**Files:**
- Create: `backend/app/api/commands.py`
- Modify: `backend/app/main.py` (wire CommandStore + router)
- Test: `backend/tests/test_command_api.py`

- [ ] **Step 1: Failing tests**

`backend/tests/test_command_api.py` (reuse `make_client`/`seed_ready_paper` patterns from `tests/test_review_api.py` — copy them; the FakeClaude here returns a queue of typed outputs like `tests/test_steps.py`'s):

```python
from fastapi.testclient import TestClient

from app.agent.models import IntentClassification, RewriteDraft
from app.config import Settings
from app.main import create_app
from app.store.papers import PaperStatus
# ... copy simple_doc fixture + FakeSearchClient from tests/test_review_api.py ...


class QueueClaude:
    def __init__(self, outputs):
        self.outputs = list(outputs)

    async def complete_json(self, *, system, user, output_model, max_tokens=2048):
        return self.outputs.pop(0)


def make_client(tmp_path, claude):
    settings = Settings(_env_file=None, db_path=str(tmp_path / "t.db"), anthropic_api_key="")
    app = create_app(settings, openalex=FakeSearchClient(), s2=FakeSearchClient(),
                     claude=claude)
    return TestClient(app), app


def test_command_propose_approve_roundtrip(tmp_path, simple_doc):
    claude = QueueClaude([
        IntentClassification(intent="shorten"),
        RewriteDraft(new_text="Short. [[cit-1]]", anchor_map={"cit-1": "kept"}),
    ])
    client, app = make_client(tmp_path, claude)
    seed_ready_paper(app, simple_doc)
    resp = client.post("/api/papers/p1/command", json={"command": "shorten it"})
    assert resp.status_code == 202
    rec = client.get("/api/papers/p1/command").json()
    assert rec["status"] == "proposed"
    assert rec["diff"][0]["after_text"].startswith("Short.")
    cid = rec["id"]
    ok = client.post(f"/api/papers/p1/command/{cid}/approve")
    assert ok.status_code == 200
    # IR actually changed
    paper = client.get("/api/papers/p1?style=ieee").json()["paper"]
    text = "".join(r.get("text") or "" for r in paper["sections"][0]["blocks"][0]["runs"])
    assert text.startswith("Short.")
    assert client.get("/api/papers/p1/command").json()["status"] == "applied"


def test_command_reject(tmp_path, simple_doc):
    claude = QueueClaude([
        IntentClassification(intent="shorten"),
        RewriteDraft(new_text="Short. [[cit-1]]", anchor_map={"cit-1": "kept"}),
    ])
    client, app = make_client(tmp_path, claude)
    seed_ready_paper(app, simple_doc)
    client.post("/api/papers/p1/command", json={"command": "shorten it"})
    cid = client.get("/api/papers/p1/command").json()["id"]
    assert client.post(f"/api/papers/p1/command/{cid}/reject").status_code == 200
    assert client.get("/api/papers/p1/command").json()["status"] == "rejected"
    # approve after reject -> 409
    assert client.post(f"/api/papers/p1/command/{cid}/approve").status_code == 409


def test_command_without_key_503_and_unknown_404(tmp_path, simple_doc):
    client, app = make_client(tmp_path, claude=None)
    seed_ready_paper(app, simple_doc)
    assert client.post("/api/papers/p1/command", json={"command": "x"}).status_code == 503
    client2, _ = make_client(tmp_path, claude=QueueClaude([]))
    assert client2.post("/api/papers/nope/command", json={"command": "x"}).status_code == 404
```

NOTE: the second `make_client` in the last test reuses the same tmp DB — if `papers` already has rows that's fine; we only need the 404. If the shared file causes issues, use a sub-directory.

- [ ] **Step 2: Verify failure.**

- [ ] **Step 3: Implement**

`backend/app/api/commands.py`:

```python
"""Command API: NL command -> async job -> proposed ChangeSet + diff -> approve/reject.

Approval is transactional: re-validate against the CURRENT stored IR, then
save the new IR and flip the command row in one SQLite transaction — a
violating or stale change set is never half-applied (SYSTEM_DESIGN §6.1)."""

import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel

from app.agent.commands import run_command
from app.agent.steps import command_steps
from app.api.diffvm import build_diff
from app.edit.apply import apply_ops
from app.edit.validate import validate_change
from app.store.commands import CommandRecord, CommandStatus
from app.store.papers import PaperStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/papers/{paper_id}/command", tags=["commands"])


class CommandRequest(BaseModel):
    command: str


class CommandResponse(BaseModel):
    id: str
    status: CommandStatus
    command: str
    intent: str | None = None
    error: str | None = None
    diff: list[dict] = []
    warnings: list[str] = []


def _to_response(rec: CommandRecord) -> CommandResponse:
    return CommandResponse(
        id=rec.id, status=rec.status, command=rec.command, intent=rec.intent,
        error=rec.error, diff=rec.diff, warnings=rec.warnings,
    )


@router.post("", response_model=CommandResponse, status_code=202)
async def request_command(
    paper_id: str, body: CommandRequest, background: BackgroundTasks, request: Request
) -> CommandResponse:
    state = request.app.state
    record = state.papers.get(paper_id)
    if record is None:
        raise HTTPException(status_code=404, detail="unknown paper id")
    if record.status != PaperStatus.READY:
        raise HTTPException(status_code=409, detail=f"paper is {record.status}, not ready")
    if state.claude is None:
        raise HTTPException(
            status_code=503,
            detail="ANTHROPIC_API_KEY is not configured; commands are unavailable",
        )
    existing = state.commands.latest(paper_id)
    if existing is not None and existing.status == CommandStatus.RUNNING:
        raise HTTPException(status_code=409, detail="a command is already running")
    command_id = uuid.uuid4().hex
    state.commands.create(command_id, paper_id, body.command)
    background.add_task(run_command_job, command_id, paper_id, body.command, state)
    return CommandResponse(id=command_id, status=CommandStatus.RUNNING, command=body.command)


@router.get("", response_model=CommandResponse)
async def get_command(paper_id: str, request: Request) -> CommandResponse:
    rec = request.app.state.commands.latest(paper_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="no command for this paper")
    return _to_response(rec)


@router.post("/{command_id}/approve", response_model=CommandResponse)
async def approve_command(paper_id: str, command_id: str, request: Request) -> CommandResponse:
    state = request.app.state
    rec = state.commands.get(command_id)
    if rec is None or rec.paper_id != paper_id:
        raise HTTPException(status_code=404, detail="unknown command id")
    if rec.status != CommandStatus.PROPOSED:
        raise HTTPException(status_code=409, detail=f"command is {rec.status}, not proposed")
    doc = state.papers.load_ir(paper_id)
    after = apply_ops(doc, rec.ops)
    violations = validate_change(doc, after, rec.ops)
    if violations:
        state.commands.set_status(command_id, CommandStatus.FAILED,
                                  error="; ".join(violations))
        raise HTTPException(status_code=409, detail={"violations": violations})
    state.papers.save_ir(paper_id, after)
    state.commands.set_status(command_id, CommandStatus.APPLIED)
    logger.info("command applied paper=%s command=%s ops=%d", paper_id, command_id,
                len(rec.ops))
    return _to_response(state.commands.get(command_id))


@router.post("/{command_id}/reject", response_model=CommandResponse)
async def reject_command(paper_id: str, command_id: str, request: Request) -> CommandResponse:
    state = request.app.state
    rec = state.commands.get(command_id)
    if rec is None or rec.paper_id != paper_id:
        raise HTTPException(status_code=404, detail="unknown command id")
    if rec.status != CommandStatus.PROPOSED:
        raise HTTPException(status_code=409, detail=f"command is {rec.status}, not proposed")
    state.commands.set_status(command_id, CommandStatus.REJECTED)
    return _to_response(state.commands.get(command_id))


async def run_command_job(command_id: str, paper_id: str, command: str, state) -> None:
    commands = state.commands
    try:
        doc = state.papers.load_ir(paper_id)
        if doc is None:
            raise RuntimeError("paper has no stored IR")
        logger.info("command started paper=%s: %.80s", paper_id, command)
        proposal = await run_command(
            doc, command, steps=command_steps(state.claude),
            openalex=state.openalex, s2=state.s2,
        )
        if proposal.violations:
            raise RuntimeError("guard violations: " + "; ".join(proposal.violations))
        after = apply_ops(doc, proposal.ops)
        diff = build_diff(doc, after, proposal.ops, style="ieee")
        commands.save_proposal(command_id, intent=proposal.intent, ops=proposal.ops,
                               diff=diff, warnings=proposal.warnings)
        logger.info("command proposed paper=%s ops=%d warnings=%d", paper_id,
                    len(proposal.ops), len(proposal.warnings))
    except Exception as exc:  # noqa: BLE001 — surfaced honestly, never stuck "running"
        logger.exception("command failed paper=%s", paper_id)
        commands.set_status(command_id, CommandStatus.FAILED, error=f"command failed: {exc}")
```

`backend/app/main.py`: import + wire `app.state.commands = CommandStore(conn)` and `app.include_router(commands_router)` (import as `from app.api.commands import router as commands_router`, `from app.store.commands import CommandStore`).

Note on "transactional": `save_ir` and `set_status` are two sequential `with conn:` transactions. True single-transaction would need a combined method; at SQLite/dev scale the failure window is acceptable — add a one-line comment in `approve_command` noting it (`# two commits; combined-tx is a prod hardening item`) and add it to the tech-debt register at the end.

- [ ] **Step 4: Tests pass** — full suite (**165**).

- [ ] **Step 5: Commit** — `git add backend/app/api/ backend/app/main.py backend/tests/test_command_api.py && git commit -m "feat: command API — propose, poll, approve, reject"`

---

### Task 8: Frontend — command panel with diff + approve/reject

**Files:**
- Modify: `frontend/src/api/types.ts`
- Modify: `frontend/src/api/client.ts`
- Create: `frontend/src/views/CommandPanel.tsx`
- Modify: `frontend/src/views/ParseView.tsx` (mount; add onApplied)
- Modify: `frontend/src/App.tsx` (refetch on apply)
- Modify: `frontend/src/index.css` (diff styles)

- [ ] **Step 1: Types** — append to `types.ts`:

```ts
export type CommandStatus = 'running' | 'proposed' | 'applied' | 'rejected' | 'failed'

export interface BlockDiffVM {
  block_id: string
  before_text: string
  after_text: string
  citations_added: string[]
  citations_removed: string[]
}

export interface CommandResponse {
  id: string
  status: CommandStatus
  command: string
  intent?: string | null
  error?: string | null
  diff: BlockDiffVM[]
  warnings: string[]
}
```

- [ ] **Step 2: Client** — append to `client.ts` (merge imports):

```ts
export async function requestCommand(paperId: string, command: string): Promise<CommandResponse> {
  const resp = await fetch(`/api/papers/${paperId}/command`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ command }),
  })
  if (!resp.ok) {
    const detail = await resp.json().then((b) => b.detail).catch(() => resp.status)
    throw new Error(`command failed: ${JSON.stringify(detail)}`)
  }
  return resp.json()
}

export async function getCommand(paperId: string): Promise<CommandResponse> {
  const resp = await fetch(`/api/papers/${paperId}/command`)
  if (!resp.ok) throw new Error(`command fetch failed: ${resp.status}`)
  return resp.json()
}

export async function resolveCommand(
  paperId: string, commandId: string, action: 'approve' | 'reject',
): Promise<CommandResponse> {
  const resp = await fetch(`/api/papers/${paperId}/command/${commandId}/${action}`, {
    method: 'POST',
  })
  if (!resp.ok) {
    const detail = await resp.json().then((b) => b.detail).catch(() => resp.status)
    throw new Error(`${action} failed: ${JSON.stringify(detail)}`)
  }
  return resp.json()
}
```

- [ ] **Step 3: CommandPanel**

`frontend/src/views/CommandPanel.tsx`:

```tsx
import { useEffect, useRef, useState } from 'react'
import { getCommand, requestCommand, resolveCommand } from '../api/client'
import type { CommandResponse } from '../api/types'

const POLL_MS = 2000

export function CommandPanel({
  paperId,
  onApplied,
}: {
  paperId: string
  onApplied: () => void
}) {
  const [text, setText] = useState('')
  const [cmd, setCmd] = useState<CommandResponse | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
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

  const run = async () => {
    if (!text.trim()) return
    setError(null)
    setBusy(true)
    try {
      setCmd(await requestCommand(paperId, text.trim()))
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  const decide = async (action: 'approve' | 'reject') => {
    if (!cmd) return
    setBusy(true)
    setError(null)
    try {
      const resp = await resolveCommand(paperId, cmd.id, action)
      setCmd(resp)
      if (resp.status === 'applied') onApplied()
    } catch (err) {
      setError(String(err))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="command-panel">
      <h2>Edit with a command</h2>
      <p className="hint">
        e.g. “make the introduction shorter” or “add citations to the methods section”.
        Edits never break citations — every change passes the citation guard first.
      </p>
      <textarea
        value={text}
        onChange={(e) => setText(e.target.value)}
        rows={2}
        placeholder="Describe the edit…"
        disabled={busy || cmd?.status === 'running'}
      />
      <button onClick={run} disabled={busy || !text.trim() || cmd?.status === 'running'}>
        {cmd?.status === 'running' ? 'Working…' : 'Propose edit'}
      </button>
      {error && <p className="error">{error}</p>}
      {cmd?.status === 'running' && <p>Drafting and validating the change…</p>}
      {cmd?.status === 'failed' && <p className="error">Command failed: {cmd.error}</p>}
      {cmd?.status === 'applied' && <p className="applied-note">✓ Change applied.</p>}
      {cmd?.status === 'rejected' && <p className="hint">Change rejected — nothing was modified.</p>}
      {cmd?.status === 'proposed' && (
        <div className="proposal">
          <p className="hint">
            Proposed change ({cmd.intent}) — {cmd.diff.length} paragraph
            {cmd.diff.length === 1 ? '' : 's'} affected. Nothing is applied until you approve.
          </p>
          {cmd.warnings.length > 0 && (
            <ul className="warnings">
              {cmd.warnings.map((w, i) => (
                <li key={i} className="hint">{w}</li>
              ))}
            </ul>
          )}
          {cmd.diff.map((d) => (
            <div key={d.block_id} className="block-diff">
              <p className="diff-target">
                <a className="warning-link" href={`#${d.block_id}`}>{d.block_id}</a>
              </p>
              {d.before_text && <p className="diff-before">{d.before_text}</p>}
              <p className="diff-after">{d.after_text}</p>
              {(d.citations_added.length > 0 || d.citations_removed.length > 0) && (
                <p className="finding-meta">
                  {d.citations_added.map((c, i) => (
                    <span key={`a${i}`} className="badge ok">+ {c}</span>
                  ))}{' '}
                  {d.citations_removed.map((c, i) => (
                    <span key={`r${i}`} className="badge bad">− {c}</span>
                  ))}
                </p>
              )}
            </div>
          ))}
          {cmd.diff.length === 0 && (
            <p className="hint">No applicable changes were produced.</p>
          )}
          <div className="proposal-actions">
            <button onClick={() => decide('approve')} disabled={busy || cmd.diff.length === 0}>
              Approve & apply
            </button>
            <button className="secondary" onClick={() => decide('reject')} disabled={busy}>
              Reject
            </button>
          </div>
        </div>
      )}
    </section>
  )
}
```

- [ ] **Step 4: Mount + refetch**

`ParseView.tsx`: Props gain `onApplied: () => void`; render `<CommandPanel paperId={paperId} onApplied={onApplied} />` between ReportPanel and ReviewPanel in the agent rail. `App.tsx`: pass `onApplied={() => { /* refetch */ }}` — implement refetch by calling `getPaper(paperId, style).then(setResponse)` (extract a small `refetch` function near the poll effect; ignore errors via the same setUploadError path).

`index.css` additions:

```css
.command-panel textarea {
  width: 100%;
  font: inherit;
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 0.5rem;
  margin: 0.5rem 0;
  resize: vertical;
}
.block-diff { border-top: 1px solid var(--border); padding: 0.5rem 0; }
.diff-target { margin: 0 0 0.2rem; font-size: 0.8rem; }
.diff-before {
  background: #fef2f2;
  text-decoration: line-through;
  color: var(--muted);
  padding: 0.35rem 0.5rem;
  border-radius: 6px;
  margin: 0.2rem 0;
}
.diff-after {
  background: #f0fdf4;
  padding: 0.35rem 0.5rem;
  border-radius: 6px;
  margin: 0.2rem 0;
}
.proposal-actions { display: flex; gap: 0.6rem; margin-top: 0.6rem; }
.applied-note { color: var(--ok); font-weight: 600; }
.command-panel .warnings { padding-left: 1rem; }
```

- [ ] **Step 5: Verify** — `npm run build` clean.

- [ ] **Step 6: Commit** — `git add frontend/src/ && git commit -m "feat: command panel — propose, diff, approve/reject"`

---

### Task 9: LaTeX export module

**Files:**
- Create: `backend/app/export/__init__.py` (empty)
- Create: `backend/app/export/latex.py`
- Test: `backend/tests/test_export.py`

Decision (2026-06-10): the export bibliography includes **every** reference, cited or not. Mechanics (spec §1): body uses `\cite{ref-id}`; `thebibliography` entries are citeproc-formatted strings in citeproc order, uncited references appended after all cited ones (their numbers come after — cited numbering is untouched). citeproc numeric entries embed their own "[1] "/"1. " prefixes — strip those, LaTeX renumbers via `\bibitem` (same order, same numbers).

- [ ] **Step 1: Failing tests**

`backend/tests/test_export.py` (copy `make_doc` from `tests/test_apply.py`, then extend it with an uncited reference):

```python
from app.export.latex import export_latex
# ... make_doc helper ...
from app.ir.models import Reference, Resolution, ResolutionStatus


def doc_with_uncited():
    doc = make_doc()
    doc.references.append(Reference(id="ref-2", raw_string="Uncited entry, 2021.",
                                    csl={"title": "Uncited entry"},
                                    resolution=Resolution(status=ResolutionStatus.UNRESOLVED)))
    return doc


def test_structure_and_cite_markers():
    tex = export_latex(make_doc(), style="ieee")
    assert "\\documentclass" in tex and "\\begin{document}" in tex and "\\end{document}" in tex
    assert "\\section{Intro}" in tex
    assert "\\cite{ref-1}" in tex
    assert "text and citations only" in tex.lower()  # honest scope statement


def test_every_reference_exported_even_uncited():
    tex = export_latex(doc_with_uncited(), style="ieee")
    assert "\\bibitem{ref-1}" in tex and "\\bibitem{ref-2}" in tex
    # cited entries come first (citeproc order), uncited appended after
    assert tex.index("\\bibitem{ref-1}") < tex.index("\\bibitem{ref-2}")


def test_numeric_prefix_stripped_from_entries():
    tex = export_latex(make_doc(), style="ieee")
    bib = tex[tex.index("\\begin{thebibliography}"):]
    import re
    assert not re.search(r"\\bibitem\{ref-\d+\}\s*\[\d+\]", bib)


def test_latex_specials_escaped():
    doc = make_doc()
    doc.sections[0].blocks[0].content[0].text = "50% of $x_i$ & #1 {braces} ~a ^b \\cmd "
    tex = export_latex(doc, style="ieee")
    assert "50\\%" in tex and "\\&" in tex and "\\#" in tex
    assert "\\_" in tex and "\\{" in tex and "\\}" in tex
    assert "\\textbackslash{}" in tex


def test_multi_reference_citation_renders_one_cite():
    doc = make_doc()
    doc.citations[0].reference_ids = ["ref-1", "ref-2"]
    doc.references.append(Reference(id="ref-2", raw_string="Another, 2020.",
                                    csl={"title": "Another"},
                                    resolution=Resolution(status=ResolutionStatus.UNRESOLVED)))
    tex = export_latex(doc, style="ieee")
    assert "\\cite{ref-1,ref-2}" in tex
```

- [ ] **Step 2: Verify failure.**

- [ ] **Step 3: Implement**

`backend/app/export/latex.py`:

```python
"""IR -> LaTeX export (spec §1 mechanics; decision 2026-06-10: every reference
ships, cited or not).

Body: \\cite{ref-id} markers at the CitationNodes. Bibliography: a
thebibliography whose \\bibitem entries are citeproc-formatted strings in
citeproc order; uncited references are appended AFTER all cited ones via
synthetic trailing anchors, so cited numbering is unchanged and LaTeX's
\\bibitem auto-numbering matches citeproc's. citeproc numeric styles embed
their own "[1] "/"1. " prefixes in entry text — stripped here because
\\bibitem prints the number itself.
"""

import re

from app.ir.models import Block, CitationNode, Document, InTextCitation, Section, TextRun
from app.references.render import render_document

_ESCAPES = {
    "\\": "\\textbackslash{}",
    "&": "\\&",
    "%": "\\%",
    "$": "\\$",
    "#": "\\#",
    "_": "\\_",
    "{": "\\{",
    "}": "\\}",
    "~": "\\textasciitilde{}",
    "^": "\\textasciicircum{}",
}
_ESCAPE_RE = re.compile("|".join(re.escape(k) for k in _ESCAPES))
_NUMERIC_PREFIX = re.compile(r"^(\[\d+\]|\d+\.)\s*")

HEADER_NOTE = (
    "% Exported by Paper Improvement Agent.\n"
    "% Scope: text and citations only — figures, tables, and display equations\n"
    "% are not exported (parsing scope, see README known limitations).\n"
)


def _escape(text: str) -> str:
    return _ESCAPE_RE.sub(lambda m: _ESCAPES[m.group(0)], text)


def _bibliography_for_all_refs(doc: Document) -> tuple[list[str], list[str]]:
    """Returns (ordered ref ids, formatted entries) covering EVERY reference.

    Uncited refs get synthetic anchors in a trailing scratch block (never
    exported as prose), so citeproc emits one consistently-ordered bibliography.
    """
    cited = {rid for c in doc.citations for rid in c.reference_ids}
    scratch = doc.model_copy(deep=True)
    extra_nodes = []
    for i, ref in enumerate(doc.references):
        if ref.id in cited:
            continue
        cid = f"cit-export-{i}"
        scratch.citations.append(
            InTextCitation(id=cid, reference_ids=[ref.id],
                           block_id="sec-export/p-1", context_sentence="")
        )
        extra_nodes.append(CitationNode(citation_id=cid))
    if extra_nodes:
        scratch.sections.append(
            Section(id="sec-export", heading="", blocks=[
                Block(id="sec-export/p-1", content=extra_nodes)
            ])
        )
    rendered = render_document(scratch, style=_bibliography_for_all_refs.style)
    # citeproc bibliography order == first-citation order over the scratch doc
    order: list[str] = []
    seen: set[str] = set()
    for anchor in _anchors_in_document_order(scratch):
        for rid in anchor.reference_ids:
            if rid not in seen:
                seen.add(rid)
                order.append(rid)
    entries = [_NUMERIC_PREFIX.sub("", e) for e in rendered.bibliography]
    return order, entries


def _anchors_in_document_order(doc: Document) -> list[InTextCitation]:
    anchors = {c.id: c for c in doc.citations}
    out = []
    for section in doc.sections:
        for block in section.blocks:
            for node in block.content:
                if node.kind == "citation" and node.citation_id in anchors:
                    out.append(anchors[node.citation_id])
    return out


def export_latex(doc: Document, style: str = "ieee") -> str:
    _bibliography_for_all_refs.style = style  # see note below
    anchors = {c.id: c for c in doc.citations}
    lines = [
        HEADER_NOTE,
        "\\documentclass{article}",
        f"\\title{{{_escape(doc.metadata.title)}}}",
        f"\\author{{{_escape(', '.join(doc.metadata.authors))}}}",
        "\\begin{document}",
        "\\maketitle",
    ]
    if doc.metadata.abstract:
        lines += ["\\begin{abstract}", _escape(doc.metadata.abstract), "\\end{abstract}"]
    for section in doc.sections:
        lines.append(f"\\section{{{_escape(section.heading)}}}")
        for block in section.blocks:
            parts = []
            for node in block.content:
                if node.kind == "text":
                    parts.append(_escape(node.text))
                else:
                    anchor = anchors.get(node.citation_id)
                    keys = ",".join(anchor.reference_ids) if anchor else ""
                    parts.append(f"\\cite{{{keys}}}")
            lines.append("".join(parts))
            lines.append("")
    order, entries = _bibliography_for_all_refs(doc)
    lines.append(f"\\begin{{thebibliography}}{{{len(order)}}}")
    for rid, entry in zip(order, entries):
        lines.append(f"\\bibitem{{{rid}}} {_escape(entry)}")
    lines.append("\\end{thebibliography}")
    lines.append("\\end{document}")
    return "\n".join(lines)
```

IMPLEMENTATION NOTE: the `_bibliography_for_all_refs.style` attribute hack in the plan is ugly — implement it properly instead: make `_bibliography_for_all_refs(doc, style)` take style as a normal second parameter and pass it through from `export_latex`. The test suite doesn't care; just write the clean version.

- [ ] **Step 4: Tests pass** — full suite (**170**).

- [ ] **Step 5: Commit** — `git add backend/app/export/ backend/tests/test_export.py && git commit -m "feat: LaTeX export — every reference, citeproc-ordered bibliography"`

---

### Task 10: Export API + UI download

**Files:**
- Create: `backend/app/api/export.py`
- Modify: `backend/app/main.py` (router)
- Modify: `frontend/src/App.tsx` (Export button in app bar)
- Test: `backend/tests/test_export_api.py`

- [ ] **Step 1: Failing test**

`backend/tests/test_export_api.py` (reuse make_client/seed_ready_paper/simple_doc patterns from `tests/test_review_api.py`):

```python
def test_export_returns_tex_attachment(tmp_path, simple_doc):
    client, app = make_client(tmp_path, claude=None)
    seed_ready_paper(app, simple_doc)
    resp = client.get("/api/papers/p1/export?style=ieee")
    assert resp.status_code == 200
    assert "tex" in resp.headers["content-type"]
    assert "attachment" in resp.headers["content-disposition"]
    assert "\\begin{document}" in resp.text


def test_export_unready_409_unknown_404(tmp_path):
    client, app = make_client(tmp_path, claude=None)
    assert client.get("/api/papers/nope/export").status_code == 404
    app.state.papers.create("p1", "f.pdf")
    assert client.get("/api/papers/p1/export").status_code == 409
```

- [ ] **Step 2: Verify failure.**

- [ ] **Step 3: Implement**

`backend/app/api/export.py`:

```python
"""Export API: the current IR as LaTeX, every reference included."""

from fastapi import APIRouter, HTTPException, Request, Response

from app.export.latex import export_latex
from app.references.render import SUPPORTED_STYLES
from app.store.papers import PaperStatus

router = APIRouter(prefix="/api/papers/{paper_id}/export", tags=["export"])


@router.get("")
async def export_paper(paper_id: str, request: Request, style: str = "ieee") -> Response:
    if style not in SUPPORTED_STYLES:
        raise HTTPException(status_code=400, detail=f"unsupported style {style!r}")
    state = request.app.state
    record = state.papers.get(paper_id)
    if record is None:
        raise HTTPException(status_code=404, detail="unknown paper id")
    if record.status != PaperStatus.READY:
        raise HTTPException(status_code=409, detail=f"paper is {record.status}, not ready")
    doc = state.papers.load_ir(paper_id)
    tex = export_latex(doc, style=style)
    filename = (record.filename.rsplit(".", 1)[0] or "paper") + ".tex"
    return Response(
        content=tex,
        media_type="application/x-tex",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
```

Wire the router in `main.py`.

Frontend: in `App.tsx` app-bar actions (ready state), add before "New paper":

```tsx
<button
  className="secondary"
  onClick={() => window.open(`/api/papers/${paperId}/export?style=${style}`, '_blank')}
>
  Export LaTeX
</button>
```

- [ ] **Step 4: Tests pass** — full suite (**172**); `npm run build` clean.

- [ ] **Step 5: Commit** — `git add backend/app/api/export.py backend/app/main.py backend/tests/test_export_api.py frontend/src/App.tsx && git commit -m "feat: LaTeX export endpoint and download button"`

---

### Task 11: Dockerfiles + compose finalization

**Files:**
- Create: `backend/Dockerfile`
- Create: `frontend/Dockerfile`
- Create: `frontend/nginx.conf`
- Modify: `docker-compose.yml`
- Create: `backend/.dockerignore`, `frontend/.dockerignore`

- [ ] **Step 1: backend/Dockerfile**

```dockerfile
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev
COPY app ./app
ENV PATH="/app/.venv/bin:$PATH"
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

`backend/.dockerignore`: `.venv`, `data`, `__pycache__`, `tests`, `.pytest_cache`.

- [ ] **Step 2: frontend/Dockerfile + nginx.conf**

```dockerfile
FROM node:20-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM nginx:alpine
COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 80
```

`frontend/nginx.conf`:

```nginx
server {
    listen 80;
    location /api/ {
        proxy_pass http://backend:8000;
        proxy_set_header Host $host;
        client_max_body_size 50m;
    }
    location / {
        root /usr/share/nginx/html;
        try_files $uri /index.html;
    }
}
```

`frontend/.dockerignore`: `node_modules`, `dist`.

- [ ] **Step 3: docker-compose.yml** — replace the stub comment with:

```yaml
  backend:
    build: ./backend
    ports:
      - "8000:8000"
    env_file:
      - .env.local
    environment:
      GROBID_URL: http://grobid:8070
      DB_PATH: /app/data/app.db
    volumes:
      - ./backend/data:/app/data
    depends_on:
      grobid:
        condition: service_healthy

  frontend:
    build: ./frontend
    ports:
      - "5173:80"
    depends_on:
      - backend
```

(`Settings` is pydantic-settings: `GROBID_URL`/`DB_PATH` env vars map to `grobid_url`/`db_path` automatically and override `.env.local` file values.)

- [ ] **Step 4: Verify** — `docker compose build` from the repo root (expect both images build; GROBID already runs). If Docker builds are slow, at minimum `docker compose config -q` must pass and the backend image must build. Then `docker compose up -d` and `uv run python -c "import httpx; print(httpx.get('http://localhost:5173/api/health', timeout=10).json())"` → `{'status': 'ok'}` (the nginx proxy path). Report honestly if anything can't be verified.

- [ ] **Step 5: Commit** — `git add backend/Dockerfile backend/.dockerignore frontend/Dockerfile frontend/nginx.conf frontend/.dockerignore docker-compose.yml && git commit -m "feat: one-command docker-compose — grobid + backend + frontend"`

---

### Task 12: README ship pass + final live e2e

**Files:**
- Modify: `README.md`

- [ ] **Step 1: README**

- Status: all four stages working (parse → resolve → review → edit/export), Plans 1–4 complete.
- Quickstart: lead with `docker compose up --build` as the one-command path (note `.env.local` must exist first); keep the native-dev path as the alternative.
- Add a short "Demo flow" list: upload PDF → parse view + report → run review → command "make the introduction shorter" → approve diff → Export LaTeX. (This doubles as the screen-recording checklist.)
- Known limitations: add "Exported author-year in-text marks render as numbers via `thebibliography` (visual fidelity limitation, spec §1)" and "approve uses two sequential commits (save IR, flip status) — single-transaction apply is a prod hardening item".
- AI-use note if not already present (per the brief): one line stating Claude Code was used for implementation with human design review.

- [ ] **Step 2: Gates** — backend `uv run pytest` (expect **172**), `uv run ruff check app tests`, frontend `npm run build`.

- [ ] **Step 3: Live e2e (GROBID + real keys)** — restart the backend (kill any stale uvicorn on :8000 first — known gotcha), upload a real PDF, then: command "make the introduction shorter" → poll → inspect diff → approve → confirm the paper re-renders with citations intact → Export LaTeX and eyeball the .tex (cite markers + full bibliography). Report results honestly.

- [ ] **Step 4: Commit** — `git add README.md && git commit -m "docs: README ship pass — compose quickstart, demo flow, limitations"`

---

## Self-review notes

- Spec coverage: 6.1 (EditOps + builders — builders live in the pipelines/appliers; propose_* naming folded into `run_command`/`apply_ops`) ✓ 6.2 (crown-jewel guard suite: silent drop, detachment, fabricated source, declared removal, valid splice) ✓ 6.3 (apply at approval; two-commit caveat documented + registered) ✓ 6.4 (classify_intent router + fixed pipelines + bounded retry ≤2 then honest warning) ✓ 6.5 (command endpoint + diff VM + approve/reject) ✓ 6.6 (command box, prose+citation diff, approve/reject) ✓ 7.1 (LaTeX export, every-reference decision, structural tests, no compile dependency) ✓ 7.2 (download button) ✓ 7.3 (compose + README + demo checklist) ✓.
- Type consistency: `EditOp`/`AnchorFate` (Task 1) used by apply (2), validator (3), pipelines (5), store (6), API (7); `CommandSteps` (4) consumed by (5) and built in (7) via `command_steps`; `CommandStatus` strings mirrored in TS (8); `SUPPORTED_STYLES` reused in export API (10).
- Known scope cuts (stretch, only if time remains after Task 12): LLM parse-repair, completeness second opinion, style auto-detect — per spec Phase 8.

---

## Outcome (2026-06-11)

All 12 tasks landed on `main` (708b3d6 … 3b636d8). Backend suite: **174 passed**, ruff clean; frontend builds clean; `docker compose up --build` brings up grobid + backend + frontend (verified: `GET http://localhost:5173/api/health` → ok through nginx).

**Live e2e through the compose stack (attention.pdf, real Claude + OpenAlex/S2 keys):**
- Command "make the introduction shorter" → classified `shorten`, scoped to Introduction, **4 paragraphs proposed in 18s, 0 warnings, citation sets identical** (guard validated every block).
- Approve → applied; intro re-rendered shortened with all citation labels `[1]…[12]` intact and renumbering untouched.
- Export → `attention.tex` attachment: 58 `\cite` markers, **40 `\bibitem` = all 40 references (cited + uncited per the 2026-06-10 decision)**, honest scope note in the header.
- Adversarial review of the citation guard tried 8 attack constructions (cross-block anchor_map abuse, two-op remove/re-include, duplicate nodes, anchor.block_id staleness, invented tokens, empty-ops mutation…) — all blocked; appliers additionally hardened to scope REMOVED declarations to the target block.

## Tech-debt register

1. **Approve = two sequential SQLite commits** (save IR, flip command status) — single-transaction apply is a prod hardening item (also in README).
2. **An older PROPOSED command can be approved after a newer one** — re-validation against the current IR keeps it safe; UX-wise consider invalidating superseded proposals.
3. **Diff labels render with style="ieee" hardcoded** in the command job — cosmetic only.
4. **citeproc-py renders APA bibliographies in citation order** (upstream; documented in README).
5. **Panels don't resume server-side running jobs on page reload** (command + review both) — consistent pattern, low impact for the demo.
6. Carried from Plan 3: sequential claim extraction; uncited-path assess cache; `stats.supported` per (claim, ref); nondeterministic finding order.

Stretch items (Phase 8: LLM parse-repair, completeness second opinion, style auto-detect) remain unimplemented by design — time-boxed out.

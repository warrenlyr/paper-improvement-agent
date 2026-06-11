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
from app.ir.models import Block, CitationNode, Document, TextRun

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
    if classification.scope == "section" and not heading:
        # LLM said "section" but named none — same honest no-op as unknown.
        return CommandProposal(
            intent=classification.intent,
            warnings=[
                "Couldn't determine which section to target — nothing was changed. "
                "Try naming a section heading exactly as it appears."
            ],
        )
    # whole_paper: any spurious section_heading is intentionally ignored.
    sections = _scope_sections(doc, heading)
    if not sections:
        return CommandProposal(
            intent=classification.intent,
            warnings=[
                f"No section matching {classification.section_heading!r} — nothing changed."
                if heading
                else "The document has no sections — nothing changed."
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
            try:
                draft = await steps.draft_rewrite(
                    block_to_tokens(block), (instruction + feedback).strip(), citation_ids
                )
            except Exception as exc:  # noqa: BLE001 — malformed draft = failed attempt, retry
                logger.warning("draft_rewrite failed for %s: %s", block.id, exc)
                feedback = " The previous attempt produced invalid output; try again."
                continue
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

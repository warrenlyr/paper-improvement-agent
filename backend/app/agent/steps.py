"""LLM step contracts: narrow, schema-validated Claude calls (SYSTEM_DESIGN §4.1).

Each step owns one prompt and one typed output. The review pipeline receives
these as injected callables (claude_steps), so pipeline tests use fakes — no
API key, no network. classify_intent and drafting steps arrive in Plan 4.
"""

from dataclasses import dataclass
from functools import partial
from typing import Awaitable, Callable

from app.agent.models import (
    Claim,
    ClaimExtraction,
    IntentClassification,
    RelevanceAssessment,
    RewriteDraft,
    VerificationResult,
)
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

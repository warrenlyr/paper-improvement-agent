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
        works = await openalex.search(query, per_page=SEARCH_LIMIT)
        if not works:
            works = await s2.search(query, limit=SEARCH_LIMIT)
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

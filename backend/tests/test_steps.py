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

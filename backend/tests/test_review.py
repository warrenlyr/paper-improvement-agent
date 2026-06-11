from app.agent.models import (
    Claim,
    FindingType,
    RelevanceAssessment,
    VerificationResult,
    Verdict,
)
from app.agent.review import review_paper
from app.agent.steps import ReviewSteps
from app.external.models import SearchMethod, Work
from app.ir.models import (
    Block,
    CitationNode,
    Document,
    DocumentMetadata,
    ExternalSource,
    InTextCitation,
    Reference,
    Resolution,
    ResolutionStatus,
    Section,
    TextRun,
)
from app.store.claim_cache import ClaimVerificationCache, claim_fingerprint
from app.store.db import connect


def make_doc(resolved=True):
    """One section, one block, one cited ref (ref-1) + the prose for an uncited claim."""
    resolution = Resolution(
        status=ResolutionStatus.RESOLVED if resolved else ResolutionStatus.UNRESOLVED,
        source=ExternalSource.OPENALEX if resolved else None,
        matched_id="W1" if resolved else None,
        url="https://example.org/w1" if resolved else None,
        match_confidence=0.9 if resolved else None,
    )
    return Document(
        metadata=DocumentMetadata(title="P"),
        sections=[
            Section(
                id="sec-1",
                heading="Intro",
                blocks=[
                    Block(
                        id="sec-1/p-1",
                        content=[
                            TextRun(text="Cited claim text "),
                            CitationNode(citation_id="cit-1"),
                            TextRun(text=". Uncited claim text."),
                        ],
                    )
                ],
            )
        ],
        references=[Reference(id="ref-1", raw_string="raw", csl={"title": "T"}, resolution=resolution)],
        citations=[
            InTextCitation(
                id="cit-1", reference_ids=["ref-1"], block_id="sec-1/p-1",
                context_sentence="Cited claim text",
            )
        ],
    )


def make_work(external_id="W1", abstract="Relevant abstract."):
    return Work(
        external_id=external_id, source=ExternalSource.OPENALEX, title="T",
        abstract=abstract, method=SearchMethod.KEYWORD, url="https://example.org/w1",
    )


class FakeSearchClient:
    def __init__(self, works):
        self.works = works
        self.queries = []

    async def search(self, query, **kw):
        self.queries.append(query)
        return self.works

    async def fetch_by_id(self, external_id):
        return None


def make_steps(claims, verdict=Verdict.SUPPORTED, ranked=None):
    calls = {"verify": 0, "assess": 0}

    async def extract(heading, blocks):
        return claims

    async def verify(claim_text, work):
        calls["verify"] += 1
        return VerificationResult(verdict=verdict, evidence="ev")

    async def assess(claim_text, works):
        calls["assess"] += 1
        return RelevanceAssessment(
            ranked_external_ids=ranked if ranked is not None else [works[0].external_id],
            rationale="why",
        )

    return ReviewSteps(extract_claims=extract, assess_relevance=assess, verify_claim=verify), calls


def caches(tmp_path):
    conn = connect(str(tmp_path / "t.db"))
    from app.store.work_cache import WorkCache

    return WorkCache(conn), ClaimVerificationCache(conn)


CITED = Claim(block_id="sec-1/p-1", text="Cited claim text", has_citation=True, reference_ids=["ref-1"])
UNCITED = Claim(block_id="sec-1/p-1", text="Uncited claim text", has_citation=False)


async def test_supported_cited_claim_yields_no_finding_and_caches(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    work_cache.put("W1", make_work())
    steps, calls = make_steps([CITED])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([]), s2=FakeSearchClient([]),
        work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    assert result.findings == []
    assert result.stats.supported == 1 and result.stats.cited_claims == 1
    assert calls["verify"] == 1
    assert claim_cache.get(claim_fingerprint("Cited claim text"), "W1") is not None


async def test_cached_verdict_skips_verify_call(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    work_cache.put("W1", make_work())
    claim_cache.put(claim_fingerprint("Cited claim text"), "W1", Verdict.SUPPORTED, "ev", "m")
    steps, calls = make_steps([CITED])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([]), s2=FakeSearchClient([]),
        work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    assert calls["verify"] == 0 and result.stats.supported == 1


async def test_unsupported_verdict_becomes_finding(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    work_cache.put("W1", make_work())
    steps, _ = make_steps([CITED], verdict=Verdict.UNSUPPORTED)
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([]), s2=FakeSearchClient([]),
        work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.UNSUPPORTED
    assert finding.source is not None and finding.source.external_id == "W1"


async def test_unresolved_cited_ref_is_unverifiable(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    steps, calls = make_steps([CITED])
    result = await review_paper(
        make_doc(resolved=False), steps=steps, openalex=FakeSearchClient([]),
        s2=FakeSearchClient([]), work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.UNVERIFIABLE and finding.source is None
    assert calls["verify"] == 0


async def test_missing_abstract_is_unverifiable_and_cached(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    work_cache.put("W1", make_work(abstract=None))
    steps, calls = make_steps([CITED])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([]), s2=FakeSearchClient([]),
        work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.UNVERIFIABLE
    assert calls["verify"] == 0
    assert claim_cache.get(claim_fingerprint("Cited claim text"), "W1").verdict == Verdict.UNVERIFIABLE


async def test_uncited_claim_with_relevant_result(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    candidate = make_work(external_id="W9")
    steps, calls = make_steps([UNCITED])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([candidate]),
        s2=FakeSearchClient([]), work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.UNCITED_CLAIM
    assert finding.source.external_id == "W9"
    assert calls["assess"] == 1


async def test_uncited_claim_no_results_is_honest_missing_work(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    steps, calls = make_steps([UNCITED])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([]), s2=FakeSearchClient([]),
        work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.MISSING_WORK and finding.source is None
    assert calls["assess"] == 0


async def test_uncited_claim_nothing_relevant_is_missing_work(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    steps, _ = make_steps([UNCITED], ranked=[])
    result = await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([make_work("W9")]),
        s2=FakeSearchClient([]), work_cache=work_cache, claim_cache=claim_cache, model_name="m",
    )
    [finding] = result.findings
    assert finding.type == FindingType.MISSING_WORK and finding.source is None


async def test_progress_reaches_total(tmp_path):
    work_cache, claim_cache = caches(tmp_path)
    work_cache.put("W1", make_work())
    steps, _ = make_steps([CITED, UNCITED])
    seen = []
    await review_paper(
        make_doc(), steps=steps, openalex=FakeSearchClient([make_work("W9")]),
        s2=FakeSearchClient([]), work_cache=work_cache, claim_cache=claim_cache,
        model_name="m", progress_cb=lambda d, t: seen.append((d, t)),
    )
    assert seen[0] == (0, 0)        # extraction phase, total unknown
    assert seen[-1] == (2, 2)       # all claims checked

from app.agent.commands import run_command
from app.agent.models import (
    Claim, IntentClassification, RelevanceAssessment, RewriteDraft,
)
from app.agent.steps import CommandSteps
from app.edit.models import EditOpType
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
        IntentClassification(intent="shorten", scope="section", section_heading="Conclusion"),
        drafts=[],
    )
    proposal = await run_command(doc, "shorten the conclusion", steps=steps,
                                 openalex=FakeSearch([]), s2=FakeSearch([]))
    assert proposal.ops == [] and any("conclusion" in w.lower() for w in proposal.warnings)


async def test_unknown_scope_edits_nothing():
    """A targeting miss must never silently widen to the whole paper."""
    doc = make_doc()
    steps = steps_for(IntentClassification(intent="rewrite", scope="unknown"))
    proposal = await run_command(doc, "update the abstract", steps=steps,
                                 openalex=FakeSearch([]), s2=FakeSearch([]))
    assert proposal.ops == []
    assert any("nothing was changed" in w.lower() for w in proposal.warnings)


async def test_section_scope_with_null_heading_edits_nothing():
    """LLM emits scope=section but forgets section_heading — must not widen to whole paper."""
    doc = make_doc()
    steps = steps_for(IntentClassification(intent="rewrite", scope="section",
                                           section_heading=None))
    proposal = await run_command(doc, "rewrite it", steps=steps,
                                 openalex=FakeSearch([]), s2=FakeSearch([]))
    assert proposal.ops == []
    assert proposal.warnings

"""Typed contracts for the agent layer (SYSTEM_DESIGN §4.2).

Findings are read-only review output: each is grounded in a real Work fetched
from an external API, or carries an explicit null source with an honest
message. `uncertain` verdicts surface as weak_support findings.
"""

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from app.external.models import Work


class Verdict(StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    UNCERTAIN = "uncertain"
    UNVERIFIABLE = "unverifiable"


class FindingType(StrEnum):
    MISSING_WORK = "missing_work"
    UNCITED_CLAIM = "uncited_claim"
    WEAK_SUPPORT = "weak_support"
    UNSUPPORTED = "unsupported"
    UNVERIFIABLE = "unverifiable"


class Claim(BaseModel):
    block_id: str
    text: str
    has_citation: bool = False
    reference_ids: list[str] = Field(default_factory=list)


class ClaimExtraction(BaseModel):
    claims: list[Claim] = Field(default_factory=list)


class RelevanceAssessment(BaseModel):
    ranked_external_ids: list[str] = Field(default_factory=list)
    rationale: str = ""


class VerificationResult(BaseModel):
    verdict: Verdict
    evidence: str = ""


class Finding(BaseModel):
    type: FindingType
    claim_text: str
    block_id: str | None = None
    message: str
    source: Work | None = None
    confidence: float | None = None


class ReviewStats(BaseModel):
    claims_total: int = 0
    cited_claims: int = 0
    uncited_claims: int = 0
    supported: int = 0


class ReviewResult(BaseModel):
    findings: list[Finding] = Field(default_factory=list)
    stats: ReviewStats = Field(default_factory=ReviewStats)


AnchorFateMap = dict[str, Literal["kept", "removed"]]


class IntentClassification(BaseModel):
    intent: Literal["shorten", "add_citations", "rewrite"]
    # whole_paper: command addresses the entire paper.
    # section: command names a part that matched a heading (section_heading set).
    # unknown: command names a part that matched NO heading — caller must warn,
    #          never widen to the whole paper.
    scope: Literal["whole_paper", "section", "unknown"] = "whole_paper"
    section_heading: str | None = None  # meaningful only when scope == "section"
    instruction: str = ""               # normalized instruction for rewrite intent


class RewriteDraft(BaseModel):
    new_text: str
    anchor_map: AnchorFateMap = Field(default_factory=dict)

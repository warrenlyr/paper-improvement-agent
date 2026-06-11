"""The IR (Intermediate Representation): the canonical per-document data model.

Everything downstream of parsing reads/writes this — never raw PDF or raw text.
See docs/SYSTEM_DESIGN.md §2. Two lists, two jobs:
- references[] (CSL-JSON) = WHAT is cited (bibliography; no position).
- citations[] (anchors)   = WHERE each marker appears (one per occurrence).
Position is structural: a CitationNode in a block's ordered inline nodes.
"""

from enum import StrEnum
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, Field


class ParseStatus(StrEnum):
    PARSED = "parsed"
    UNPARSEABLE = "unparseable"


class ResolutionStatus(StrEnum):
    PENDING = "pending"
    RESOLVED = "resolved"
    UNRESOLVED = "unresolved"


class ExternalSource(StrEnum):
    OPENALEX = "openalex"
    SEMANTIC_SCHOLAR = "semantic_scholar"


class BlockKind(StrEnum):
    PARAGRAPH = "paragraph"
    CAPTION = "caption"
    LIST_ITEM = "list_item"


class TextRun(BaseModel):
    kind: Literal["text"] = "text"  # Literal, not enum: pydantic discriminated-union tag
    text: str


class CitationNode(BaseModel):
    kind: Literal["citation"] = "citation"  # Literal, not enum: pydantic discriminated-union tag
    citation_id: str


InlineNode = Annotated[Union[TextRun, CitationNode], Field(discriminator="kind")]


class Block(BaseModel):
    id: str  # stable, e.g. "sec-3/p-2"
    kind: BlockKind = BlockKind.PARAGRAPH
    content: list[InlineNode]


class Section(BaseModel):
    id: str  # stable, e.g. "sec-3"
    heading: str
    level: int = 1
    blocks: list[Block]


class InTextCitation(BaseModel):
    """An anchor: one per marker occurrence, captured at parse time."""

    id: str  # stable, e.g. "cit-12"; referenced by a CitationNode in some block
    reference_ids: list[str] = Field(min_length=1)
    block_id: str
    context_sentence: str


class Resolution(BaseModel):
    status: ResolutionStatus = ResolutionStatus.PENDING
    source: ExternalSource | None = None
    matched_id: str | None = None
    url: str | None = None
    match_confidence: float | None = None


class Reference(BaseModel):
    id: str  # stable, e.g. "ref-12"
    raw_string: str  # exactly as parsed from the PDF
    csl: dict[str, Any] = Field(default_factory=dict)  # CSL-JSON (may be partial after parse)
    parse_confidence: float = 0.0
    parse_status: ParseStatus = ParseStatus.PARSED
    resolution: Resolution = Field(default_factory=Resolution)


class ParseReport(BaseModel):
    overall_confidence: float = 0.0
    warnings: list[str] = Field(default_factory=list)
    unparseable_refs: list[str] = Field(default_factory=list)
    suspected_missing: list[str] = Field(default_factory=list)
    low_confidence_items: list[str] = Field(default_factory=list)


class DocumentMetadata(BaseModel):
    title: str = ""
    authors: list[str] = Field(default_factory=list)
    abstract: str = ""
    doi: str | None = None
    detected_style: str | None = None
    source_filename: str = ""


class Document(BaseModel):
    metadata: DocumentMetadata
    sections: list[Section]
    references: list[Reference]
    citations: list[InTextCitation]
    parse_report: ParseReport = Field(default_factory=ParseReport)

"""Normalized external-work model (SYSTEM_DESIGN §4.2).

Every search/fetch result becomes a Work; `method` is the honest label of how
the result was found (keyword | relevance | embedding) — never overstated.
"""

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from app.ir.models import ExternalSource


class SearchMethod(StrEnum):
    KEYWORD = "keyword"
    RELEVANCE = "relevance"
    EMBEDDING = "embedding"


class Work(BaseModel):
    external_id: str
    source: ExternalSource
    title: str
    authors: list[str] = Field(default_factory=list)
    year: int | None = None
    url: str | None = None
    csl: dict[str, Any] = Field(default_factory=dict)
    abstract: str | None = None
    method: SearchMethod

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

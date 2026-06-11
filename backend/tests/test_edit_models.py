from app.edit.models import AnchorFate, EditOp, EditOpType
from app.external.models import SearchMethod, Work
from app.ir.models import ExternalSource, TextRun


def test_editop_roundtrip_with_nodes_and_work():
    work = Work(
        external_id="W1", source=ExternalSource.OPENALEX, title="T",
        method=SearchMethod.KEYWORD,
    )
    op = EditOp(
        type=EditOpType.REWRITE_BLOCK,
        block_id="sec-1/p-1",
        new_content=[TextRun(text="hello")],
        anchor_map={"cit-1": AnchorFate.KEPT, "cit-2": AnchorFate.REMOVED},
        work=work,
    )
    again = EditOp.model_validate_json(op.model_dump_json())
    assert again == op
    assert again.new_content[0].text == "hello"


def test_editop_defaults():
    op = EditOp(type=EditOpType.ADD_CITATION, block_id="sec-1/p-1")
    assert op.anchor_map == {} and op.new_content is None and op.work is None

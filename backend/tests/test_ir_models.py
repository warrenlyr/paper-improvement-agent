from app.ir.models import Block, CitationNode, Document, TextRun
from tests.helpers import make_document


def test_document_json_round_trip():
    doc = make_document()
    restored = Document.model_validate_json(doc.model_dump_json())
    assert restored == doc
    restored_block = restored.sections[0].blocks[0]
    assert isinstance(restored_block.content[0], TextRun)
    assert isinstance(restored_block.content[1], CitationNode)


def test_inline_nodes_parse_by_kind():
    block = Block.model_validate(
        {
            "id": "sec-0/p-0",
            "content": [
                {"kind": "text", "text": "Prior work exists "},
                {"kind": "citation", "citation_id": "cit-0"},
            ],
        }
    )
    assert isinstance(block.content[0], TextRun)
    assert isinstance(block.content[1], CitationNode)


def test_reference_defaults_are_honest():
    doc = make_document()
    ref = doc.references[0]
    assert ref.parse_status == "parsed"
    assert ref.resolution.status == "pending"


def test_status_fields_are_enums_that_serialize_as_strings():
    from app.ir.models import ParseStatus, ResolutionStatus

    doc = make_document()
    assert doc.references[0].parse_status is ParseStatus.PARSED
    assert doc.references[0].resolution.status is ResolutionStatus.PENDING
    dumped = doc.model_dump(mode="json")
    assert dumped["references"][0]["parse_status"] == "parsed"
    assert dumped["references"][0]["resolution"]["status"] == "pending"

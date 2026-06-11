import pytest
from fastapi.testclient import TestClient

from app.config import Settings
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
from app.main import create_app
from app.store.papers import PaperStatus


class FakeSearchClient:
    async def search(self, query, **kw):
        return []

    async def fetch_by_id(self, external_id):
        return None

    async def fetch_by_doi(self, doi):
        return None


@pytest.fixture
def simple_doc():
    """Minimal valid Document — mirrors make_doc() in tests/test_review.py."""
    resolution = Resolution(
        status=ResolutionStatus.RESOLVED,
        source=ExternalSource.OPENALEX,
        matched_id="W1",
        url="https://example.org/w1",
        match_confidence=0.9,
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
                            TextRun(text="."),
                        ],
                    )
                ],
            )
        ],
        references=[
            Reference(id="ref-1", raw_string="raw", csl={"title": "T"}, resolution=resolution)
        ],
        citations=[
            InTextCitation(
                id="cit-1", reference_ids=["ref-1"], block_id="sec-1/p-1",
                context_sentence="Cited claim text",
            )
        ],
    )


def make_client(tmp_path, claude=None):
    settings = Settings(
        _env_file=None, db_path=str(tmp_path / "t.db"), anthropic_api_key=""
    )
    app = create_app(
        settings, openalex=FakeSearchClient(), s2=FakeSearchClient(), claude=claude
    )
    return TestClient(app), app


def seed_ready_paper(app, doc):
    app.state.papers.create("p1", "f.pdf")
    app.state.papers.save_ir("p1", doc)
    app.state.papers.set_status("p1", PaperStatus.READY)


def test_export_returns_tex_attachment(tmp_path, simple_doc):
    client, app = make_client(tmp_path, claude=None)
    seed_ready_paper(app, simple_doc)
    resp = client.get("/api/papers/p1/export?style=ieee")
    assert resp.status_code == 200
    assert "tex" in resp.headers["content-type"]
    assert "attachment" in resp.headers["content-disposition"]
    assert "\\begin{document}" in resp.text


def test_export_unready_409_unknown_404_badstyle_400(tmp_path):
    client, app = make_client(tmp_path, claude=None)
    assert client.get("/api/papers/nope/export").status_code == 404
    app.state.papers.create("p1", "f.pdf")
    assert client.get("/api/papers/p1/export").status_code == 409
    assert client.get("/api/papers/p1/export?style=bogus").status_code == 400

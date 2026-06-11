import pytest
from fastapi.testclient import TestClient

from app.agent.models import ClaimExtraction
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


class FakeClaude:
    """Returns an empty claim extraction for every call — review completes with 0 claims."""

    async def complete_json(self, *, system, user, output_model, max_tokens=2048):
        return ClaimExtraction()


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


def test_post_without_api_key_is_503(tmp_path, simple_doc):
    client, app = make_client(tmp_path, claude=None)
    seed_ready_paper(app, simple_doc)
    resp = client.post("/api/papers/p1/review")
    assert resp.status_code == 503


def test_post_unknown_paper_is_404(tmp_path):
    client, _ = make_client(tmp_path, claude=FakeClaude())
    assert client.post("/api/papers/nope/review").status_code == 404


def test_post_not_ready_is_409(tmp_path):
    client, app = make_client(tmp_path, claude=FakeClaude())
    app.state.papers.create("p1", "f.pdf")  # still parsing
    assert client.post("/api/papers/p1/review").status_code == 409


def test_review_roundtrip(tmp_path, simple_doc):
    client, app = make_client(tmp_path, claude=FakeClaude())
    seed_ready_paper(app, simple_doc)
    resp = client.post("/api/papers/p1/review")
    assert resp.status_code == 202
    # TestClient runs the background task before returning
    poll = client.get("/api/papers/p1/review")
    assert poll.status_code == 200
    body = poll.json()
    assert body["status"] == "done"
    assert body["result"]["stats"]["claims_total"] == 0


def test_get_without_review_is_404(tmp_path, simple_doc):
    client, app = make_client(tmp_path, claude=FakeClaude())
    seed_ready_paper(app, simple_doc)
    assert client.get("/api/papers/p1/review").status_code == 404


def test_post_while_running_is_409(tmp_path, simple_doc):
    client, app = make_client(tmp_path, claude=FakeClaude())
    seed_ready_paper(app, simple_doc)
    # seed a running review directly — TestClient would have completed a POSTed one
    app.state.reviews.create("r-running", "p1")
    resp = client.post("/api/papers/p1/review")
    assert resp.status_code == 409
    assert "already running" in resp.json()["detail"]

import pytest
from fastapi.testclient import TestClient

from app.agent.models import IntentClassification, RewriteDraft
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
    """Minimal valid Document — mirrors the fixture in tests/test_review_api.py."""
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


class QueueClaude:
    def __init__(self, outputs):
        self.outputs = list(outputs)

    async def complete_json(self, *, system, user, output_model, max_tokens=2048):
        return self.outputs.pop(0)


def make_client(tmp_path, claude):
    settings = Settings(_env_file=None, db_path=str(tmp_path / "t.db"), anthropic_api_key="")
    app = create_app(settings, openalex=FakeSearchClient(), s2=FakeSearchClient(),
                     claude=claude)
    return TestClient(app), app


def seed_ready_paper(app, doc):
    app.state.papers.create("p1", "f.pdf")
    app.state.papers.save_ir("p1", doc)
    app.state.papers.set_status("p1", PaperStatus.READY)


def test_command_propose_approve_roundtrip(tmp_path, simple_doc):
    claude = QueueClaude([
        IntentClassification(intent="shorten"),
        RewriteDraft(new_text="Short. [[cit-1]]", anchor_map={"cit-1": "kept"}),
    ])
    client, app = make_client(tmp_path, claude)
    seed_ready_paper(app, simple_doc)
    resp = client.post("/api/papers/p1/command", json={"command": "shorten it"})
    assert resp.status_code == 202
    rec = client.get("/api/papers/p1/command").json()
    assert rec["status"] == "proposed"
    assert rec["diff"][0]["after_text"].startswith("Short.")
    cid = rec["id"]
    ok = client.post(f"/api/papers/p1/command/{cid}/approve")
    assert ok.status_code == 200
    # IR actually changed
    paper = client.get("/api/papers/p1?style=ieee").json()["paper"]
    text = "".join(r.get("text") or "" for r in paper["sections"][0]["blocks"][0]["runs"])
    assert text.startswith("Short.")
    assert client.get("/api/papers/p1/command").json()["status"] == "applied"


def test_command_reject(tmp_path, simple_doc):
    claude = QueueClaude([
        IntentClassification(intent="shorten"),
        RewriteDraft(new_text="Short. [[cit-1]]", anchor_map={"cit-1": "kept"}),
    ])
    client, app = make_client(tmp_path, claude)
    seed_ready_paper(app, simple_doc)
    client.post("/api/papers/p1/command", json={"command": "shorten it"})
    cid = client.get("/api/papers/p1/command").json()["id"]
    assert client.post(f"/api/papers/p1/command/{cid}/reject").status_code == 200
    assert client.get("/api/papers/p1/command").json()["status"] == "rejected"
    # approve after reject -> 409
    assert client.post(f"/api/papers/p1/command/{cid}/approve").status_code == 409


def test_command_without_key_503_and_unknown_404(tmp_path, simple_doc):
    client, app = make_client(tmp_path, claude=None)
    seed_ready_paper(app, simple_doc)
    assert client.post("/api/papers/p1/command", json={"command": "x"}).status_code == 503
    # unknown paper must 404 even with no key configured (404 beats 503)
    assert client.post("/api/papers/nope/command", json={"command": "x"}).status_code == 404
    client2, _ = make_client(tmp_path / "second", claude=QueueClaude([]))
    assert client2.post("/api/papers/nope/command", json={"command": "x"}).status_code == 404

import pathlib

import respx
from fastapi.testclient import TestClient
from httpx import Response

from app.config import Settings
from app.main import create_app

MINIMAL = (
    pathlib.Path(__file__).parent / "fixtures" / "tei" / "minimal.tei.xml"
).read_text()


class NoResultsClient:
    async def search(self, query, **kwargs):
        return []

    async def fetch_by_doi(self, doi):
        return None


def _client(tmp_path) -> TestClient:
    settings = Settings(
        _env_file=None, grobid_url="http://grobid.test", db_path=str(tmp_path / "t.db")
    )
    app = create_app(settings, openalex=NoResultsClient(), s2=NoResultsClient())
    return TestClient(app)


@respx.mock
def test_upload_process_and_view(tmp_path):
    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(200, text=MINIMAL)
    )
    client = _client(tmp_path)
    resp = client.post(
        "/api/papers", files={"file": ("tiny.pdf", b"%PDF-fake", "application/pdf")}
    )
    assert resp.status_code == 200
    paper_id = resp.json()["id"]

    body = client.get(f"/api/papers/{paper_id}").json()
    assert body["status"] == "ready"
    assert body["filename"] == "tiny.pdf"
    paper = body["paper"]
    assert paper["title"] == "A Tiny Paper"
    assert paper["references"][0]["resolution"]["status"] == "unresolved"  # fakes find nothing
    assert paper["bibliography"]
    # sections[0] is sec-abstract; sections[1] is the Intro which has citations
    citation_runs = [
        r for b in paper["sections"][1]["blocks"] for r in b["runs"] if r["kind"] == "citation"
    ]
    assert citation_runs and citation_runs[0]["label"]


@respx.mock
def test_grobid_failure_surfaces_as_failed(tmp_path):
    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(500, text="boom")
    )
    client = _client(tmp_path)
    paper_id = client.post(
        "/api/papers", files={"file": ("x.pdf", b"%PDF", "application/pdf")}
    ).json()["id"]
    body = client.get(f"/api/papers/{paper_id}").json()
    assert body["status"] == "failed"
    assert "GROBID" in body["error"]
    assert body["paper"] is None


def test_unknown_paper_returns_404(tmp_path):
    assert _client(tmp_path).get("/api/papers/nope").status_code == 404


def test_get_paper_rejects_unknown_style(tmp_path):
    # paper id irrelevant — style guard must fire before the store lookup
    resp = _client(tmp_path).get("/api/papers/nonexistent?style=bogus")
    assert resp.status_code == 400
    assert "bogus" in resp.json()["detail"]


@respx.mock
def test_get_paper_includes_progress_fields(tmp_path):
    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(200, text=MINIMAL)
    )
    client = _client(tmp_path)
    paper_id = client.post(
        "/api/papers", files={"file": ("tiny.pdf", b"%PDF", "application/pdf")}
    ).json()["id"]
    body = client.get(f"/api/papers/{paper_id}").json()
    assert "progress_done" in body
    assert "progress_total" in body


@respx.mock
def test_process_paper_logs_lifecycle(tmp_path, caplog):
    import logging

    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(200, text=MINIMAL)
    )
    client = _client(tmp_path)
    with caplog.at_level(logging.INFO, logger="app.api.papers"):
        client.post(
            "/api/papers", files={"file": ("tiny.pdf", b"%PDF-fake", "application/pdf")}
        )
    messages = " ".join(r.getMessage() for r in caplog.records)
    assert "parse" in messages.lower()


@respx.mock
def test_style_query_switches_rendering(tmp_path):
    respx.post("http://grobid.test/api/processFulltextDocument").mock(
        return_value=Response(200, text=MINIMAL)
    )
    client = _client(tmp_path)
    paper_id = client.post(
        "/api/papers", files={"file": ("tiny.pdf", b"%PDF", "application/pdf")}
    ).json()["id"]
    paper = client.get(f"/api/papers/{paper_id}?style=apa").json()["paper"]
    # sections[0] is sec-abstract; sections[1] is the Intro which has citations
    runs = [r for b in paper["sections"][1]["blocks"] for r in b["runs"]]
    citation_run = next(r for r in runs if r["kind"] == "citation")
    assert "Hopper" in citation_run["label"]

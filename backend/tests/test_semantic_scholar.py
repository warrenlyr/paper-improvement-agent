import respx
from httpx import Response

from app.external.http import RateLimiter
from app.external.semantic_scholar import SemanticScholarClient

S2_PAPER = {
    "paperId": "abc123",
    "title": "Prior Work",
    "year": 2019,
    "authors": [{"name": "Grace Hopper"}, {"name": "Ada Lovelace"}],
    "abstract": "We study things.",
    "url": "https://www.semanticscholar.org/paper/abc123",
    "externalIds": {"DOI": "10.1234/example"},
    "venue": "Journal of Things",
}


def _client() -> SemanticScholarClient:
    return SemanticScholarClient(api_key="s2-key", limiter=RateLimiter(rate_per_sec=1000.0))


@respx.mock
async def test_search_normalizes_to_work():
    route = respx.get("https://api.semanticscholar.org/graph/v1/paper/search").mock(
        return_value=Response(200, json={"data": [S2_PAPER]})
    )
    [work] = await _client().search("prior work")
    assert work.external_id == "abc123"
    assert work.source == "semantic_scholar"
    assert work.authors == ["Grace Hopper", "Ada Lovelace"]
    assert work.abstract == "We study things."
    assert work.method == "relevance"
    assert work.csl["DOI"] == "10.1234/example"
    assert work.csl["container-title"] == "Journal of Things"
    assert route.calls.last.request.headers["x-api-key"] == "s2-key"


@respx.mock
async def test_fetch_by_doi_returns_none_on_404():
    respx.get("https://api.semanticscholar.org/graph/v1/paper/DOI:10.9/x").mock(
        return_value=Response(404)
    )
    assert await _client().fetch_by_doi("10.9/x") is None


@respx.mock
async def test_no_api_key_sends_no_header():
    route = respx.get("https://api.semanticscholar.org/graph/v1/paper/search").mock(
        return_value=Response(200, json={"data": []})
    )
    client = SemanticScholarClient(api_key="", limiter=RateLimiter(rate_per_sec=1000.0))
    assert await client.search("anything") == []
    assert "x-api-key" not in route.calls.last.request.headers

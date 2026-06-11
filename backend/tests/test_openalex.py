import respx
from httpx import Response

from app.external.http import RateLimiter
from app.external.openalex import OpenAlexClient, reconstruct_abstract

OPENALEX_WORK = {
    "id": "https://openalex.org/W2741809807",
    "doi": "https://doi.org/10.1234/example",
    "title": "Prior Work",
    "publication_year": 2019,
    "authorships": [
        {"author": {"display_name": "Grace Hopper"}},
        {"author": {"display_name": "Ada Lovelace"}},
    ],
    "primary_location": {"source": {"display_name": "Journal of Things"}},
    "abstract_inverted_index": {"We": [0], "study": [1], "things.": [2]},
}


def _client() -> OpenAlexClient:
    limiter = RateLimiter(rate_per_sec=1000.0)
    return OpenAlexClient(api_key="test-key", limiter=limiter)


def test_reconstruct_abstract_orders_words_by_position():
    inverted = {"things.": [2], "We": [0], "study": [1]}
    assert reconstruct_abstract(inverted) == "We study things."


def test_reconstruct_abstract_handles_missing():
    assert reconstruct_abstract(None) is None
    assert reconstruct_abstract({}) is None


@respx.mock
async def test_search_normalizes_to_work_with_method_tag():
    route = respx.get("https://api.openalex.org/works").mock(
        return_value=Response(200, json={"results": [OPENALEX_WORK]})
    )
    [work] = await _client().search("prior work")
    assert work.external_id == "https://openalex.org/W2741809807"
    assert work.source == "openalex"
    assert work.title == "Prior Work"
    assert work.authors == ["Grace Hopper", "Ada Lovelace"]
    assert work.year == 2019
    assert work.url == "https://doi.org/10.1234/example"
    assert work.abstract == "We study things."
    assert work.method == "keyword"  # honesty: OpenAlex search is keyword/relevance ranking
    assert work.csl["title"] == "Prior Work"
    assert work.csl["author"] == [{"literal": "Grace Hopper"}, {"literal": "Ada Lovelace"}]
    assert work.csl["issued"] == {"date-parts": [[2019]]}
    assert work.csl["container-title"] == "Journal of Things"
    sent = route.calls.last.request
    assert b"api_key=test-key" in sent.url.query


@respx.mock
async def test_fetch_by_doi_returns_work():
    respx.get("https://api.openalex.org/works/doi:10.1234/example").mock(
        return_value=Response(200, json=OPENALEX_WORK)
    )
    work = await _client().fetch_by_doi("10.1234/example")
    assert work is not None
    assert work.external_id == "https://openalex.org/W2741809807"


@respx.mock
async def test_fetch_by_doi_returns_none_on_404():
    respx.get("https://api.openalex.org/works/doi:10.9999/missing").mock(
        return_value=Response(404)
    )
    assert await _client().fetch_by_doi("10.9999/missing") is None


@respx.mock
async def test_null_author_entries_are_skipped():
    item = dict(OPENALEX_WORK)
    item["authorships"] = [{"author": None}, {"author": {"display_name": "Grace Hopper"}}]
    respx.get("https://api.openalex.org/works").mock(
        return_value=Response(200, json={"results": [item]})
    )
    [work] = await _client().search("prior work")
    assert work.authors == ["Grace Hopper"]


@respx.mock
async def test_no_api_key_sends_no_query_param():
    route = respx.get("https://api.openalex.org/works").mock(
        return_value=Response(200, json={"results": []})
    )
    client = OpenAlexClient(api_key="", limiter=RateLimiter(rate_per_sec=1000.0))
    assert await client.search("anything") == []
    assert b"api_key" not in route.calls.last.request.url.query

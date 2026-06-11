import httpx
import respx

from app.external.fetch import fetch_work
from app.external.models import SearchMethod, Work
from app.external.openalex import OpenAlexClient
from app.external.semantic_scholar import SemanticScholarClient
from app.ir.models import ExternalSource


@respx.mock
async def test_openalex_fetch_by_id_strips_url_prefix():
    route = respx.get("https://api.openalex.org/works/W123").mock(
        return_value=httpx.Response(200, json={"id": "https://openalex.org/W123", "title": "T"})
    )
    client = OpenAlexClient(api_key="")
    work = await client.fetch_by_id("https://openalex.org/W123")
    assert route.called and work.title == "T"


@respx.mock
async def test_s2_fetch_by_id():
    respx.get("https://api.semanticscholar.org/graph/v1/paper/abc123").mock(
        return_value=httpx.Response(200, json={"paperId": "abc123", "title": "T2"})
    )
    client = SemanticScholarClient(api_key="")
    work = await client.fetch_by_id("abc123")
    assert work.title == "T2"


@respx.mock
async def test_fetch_by_id_404_returns_none():
    respx.get("https://api.openalex.org/works/W404").mock(return_value=httpx.Response(404))
    client = OpenAlexClient(api_key="")
    assert await client.fetch_by_id("W404") is None


class FakeWorkCache:
    def __init__(self):
        self.store = {}

    def get(self, key):
        return self.store.get(key)

    def put(self, key, work):
        self.store[key] = work


class FakeClient:
    def __init__(self, work=None):
        self.work = work
        self.calls = 0

    async def fetch_by_id(self, external_id):
        self.calls += 1
        return self.work


def make_work():
    return Work(
        external_id="W1", source=ExternalSource.OPENALEX, title="T",
        method=SearchMethod.KEYWORD,
    )


async def test_fetch_work_cache_hit_skips_network():
    cache = FakeWorkCache()
    cache.put("W1", make_work())
    client = FakeClient()
    work = await fetch_work("W1", ExternalSource.OPENALEX, client, FakeClient(), cache)
    assert work.title == "T" and client.calls == 0


async def test_fetch_work_miss_fetches_and_caches():
    cache = FakeWorkCache()
    client = FakeClient(work=make_work())
    work = await fetch_work("W1", ExternalSource.OPENALEX, client, FakeClient(), cache)
    assert work is not None and client.calls == 1
    assert cache.get("W1") is not None

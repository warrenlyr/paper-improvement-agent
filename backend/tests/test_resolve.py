from app.external.models import Work
from app.external.resolve import RESOLVE_THRESHOLD, match_confidence, resolve_references
from app.store.db import connect
from app.store.resolution_cache import ResolutionCache
from app.store.work_cache import WorkCache
from tests.helpers import make_document, make_reference


def make_work(**overrides) -> Work:
    base = dict(
        external_id="https://openalex.org/W1",
        source="openalex",
        title="Prior Work",
        authors=["Grace Hopper"],
        year=2019,
        url="https://doi.org/10.1234/example",
        csl={"type": "article-journal", "title": "Prior Work"},
        method="keyword",
    )
    base.update(overrides)
    return Work(**base)


class FakeClient:
    def __init__(self, by_doi=None, search_results=None):
        self._by_doi = by_doi or {}
        self._search = search_results or []
        self.doi_calls: list[str] = []
        self.search_calls: list[str] = []

    async def fetch_by_doi(self, doi):
        self.doi_calls.append(doi)
        return self._by_doi.get(doi)

    async def search(self, query, **kwargs):
        self.search_calls.append(query)
        return self._search


def _caches(tmp_path):
    conn = connect(str(tmp_path / "t.db"))
    return WorkCache(conn), ResolutionCache(conn)


async def test_doi_match_resolves_via_openalex(tmp_path):
    doc = make_document()
    doc.references[0].csl["DOI"] = "10.1234/example"
    openalex = FakeClient(by_doi={"10.1234/example": make_work()})
    s2 = FakeClient()
    await resolve_references(doc, openalex, s2, *_caches(tmp_path))
    res = doc.references[0].resolution
    assert res.status == "resolved"
    assert res.source == "openalex"
    assert res.matched_id == "https://openalex.org/W1"
    assert res.url == "https://doi.org/10.1234/example"
    assert res.match_confidence >= 0.9
    assert s2.doi_calls == []  # primary hit, secondary never called


async def test_doi_falls_back_to_s2(tmp_path):
    doc = make_document()
    doc.references[0].csl["DOI"] = "10.1234/example"
    s2_work = make_work(external_id="abc123", source="semantic_scholar")
    await resolve_references(
        doc, FakeClient(), FakeClient(by_doi={"10.1234/example": s2_work}), *_caches(tmp_path)
    )
    res = doc.references[0].resolution
    assert res.status == "resolved"
    assert res.source == "semantic_scholar"


async def test_title_search_resolves_good_match(tmp_path):
    doc = make_document()  # ref-0: "Prior Work", Hopper, 2019, no DOI in helper csl... has no DOI key
    doc.references[0].csl.pop("DOI", None)
    openalex = FakeClient(search_results=[make_work()])
    await resolve_references(doc, openalex, FakeClient(), *_caches(tmp_path))
    res = doc.references[0].resolution
    assert res.status == "resolved"
    assert res.match_confidence >= RESOLVE_THRESHOLD
    assert openalex.search_calls == ["Prior Work"]


async def test_poor_match_stays_unresolved_with_score(tmp_path):
    doc = make_document()
    doc.references[0].csl.pop("DOI", None)
    wrong = make_work(title="Completely Different Subject", authors=["Nobody"], year=1971)
    await resolve_references(doc, FakeClient(search_results=[wrong]),
                             FakeClient(search_results=[wrong]), *_caches(tmp_path))
    res = doc.references[0].resolution
    assert res.status == "unresolved"
    assert res.matched_id is None
    assert res.match_confidence is not None  # best score surfaced honestly


async def test_unparseable_reference_marked_unresolved(tmp_path):
    doc = make_document()
    doc.references[0].parse_status = "unparseable"
    doc.references[0].csl = {}
    await resolve_references(doc, FakeClient(), FakeClient(), *_caches(tmp_path))
    assert doc.references[0].resolution.status == "unresolved"


async def test_doi_cache_hit_skips_network(tmp_path):
    work_cache, resolution_cache = _caches(tmp_path)
    work_cache.put("doi:10.1234/example", make_work())
    doc = make_document()
    doc.references[0].csl["DOI"] = "10.1234/example"
    openalex = FakeClient()
    await resolve_references(doc, openalex, FakeClient(), work_cache, resolution_cache)
    assert doc.references[0].resolution.status == "resolved"
    assert openalex.doi_calls == []  # served from cache


def test_match_confidence_scores_sanely():
    ref_csl = {
        "title": "Prior Work",
        "author": [{"family": "Hopper", "given": "G."}],
        "issued": {"date-parts": [[2019]]},
    }
    good = match_confidence(ref_csl, make_work())
    bad = match_confidence(
        ref_csl, make_work(title="Unrelated Topic Entirely", authors=["Nobody"], year=1971)
    )
    assert good > 0.9
    assert bad < 0.4


def test_match_confidence_handles_empty_date_parts():
    ref_csl = {"title": "Prior Work", "issued": {"date-parts": []}}
    assert match_confidence(ref_csl, make_work()) >= 0.0  # must not crash


async def test_one_failing_ref_does_not_abort_the_rest(tmp_path):
    doc = make_document()
    doc.references.append(make_reference("ref-1", title="Second Work"))

    class ExplodingClient(FakeClient):
        async def search(self, query, **kwargs):
            if query == "Prior Work":
                raise RuntimeError("boom")
            return [make_work(title="Second Work")]

    await resolve_references(doc, ExplodingClient(), FakeClient(), *_caches(tmp_path))
    assert doc.references[0].resolution.status == "unresolved"
    assert doc.references[1].resolution.status == "resolved"


async def test_doi_url_prefix_is_normalized(tmp_path):
    doc = make_document()
    doc.references[0].csl["DOI"] = "https://doi.org/10.1234/example"
    openalex = FakeClient(by_doi={"10.1234/example": make_work()})
    await resolve_references(doc, openalex, FakeClient(), *_caches(tmp_path))
    assert doc.references[0].resolution.status == "resolved"
    assert openalex.doi_calls == ["10.1234/example"]


async def test_second_resolve_uses_cached_decision_no_search(tmp_path):
    work_cache, resolution_cache = _caches(tmp_path)
    doc = make_document()
    openalex = FakeClient(search_results=[make_work()])
    await resolve_references(doc, openalex, FakeClient(), work_cache, resolution_cache)
    assert doc.references[0].resolution.status == "resolved"
    assert openalex.search_calls == ["Prior Work"]

    fresh = make_document()  # same paper re-uploaded
    openalex2 = FakeClient(search_results=[make_work()])
    await resolve_references(fresh, openalex2, FakeClient(), work_cache, resolution_cache)
    assert fresh.references[0].resolution.status == "resolved"
    assert fresh.references[0].resolution.matched_id == "https://openalex.org/W1"
    assert openalex2.search_calls == []  # served entirely from cache


async def test_resolve_reports_progress_and_completes_all(tmp_path):
    doc = make_document()
    doc.references = [make_reference(f"ref-{i}", title=f"Work {i}") for i in range(5)]
    seen = []
    await resolve_references(
        doc, FakeClient(), FakeClient(), *_caches(tmp_path),
        progress_cb=lambda done, total: seen.append((done, total)),
    )
    assert seen[-1] == (5, 5)
    assert len(seen) == 5
    assert all(r.resolution.status != "pending" for r in doc.references)


async def test_negative_decision_is_cached(tmp_path):
    work_cache, resolution_cache = _caches(tmp_path)
    wrong = make_work(title="Completely Different Subject", authors=["Nobody"], year=1971)
    doc = make_document()
    await resolve_references(doc, FakeClient(search_results=[wrong]),
                             FakeClient(search_results=[wrong]), work_cache, resolution_cache)
    assert doc.references[0].resolution.status == "unresolved"

    fresh = make_document()
    openalex2 = FakeClient(search_results=[wrong])
    await resolve_references(fresh, openalex2, FakeClient(), work_cache, resolution_cache)
    assert fresh.references[0].resolution.status == "unresolved"
    assert openalex2.search_calls == []  # no re-search for a cached no-match

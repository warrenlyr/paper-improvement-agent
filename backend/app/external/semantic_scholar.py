"""Semantic Scholar client (secondary). Free key -> 1 req/s dedicated.

Results carry method="relevance" (S2 relevance search; not embedding-based
unless we explicitly use SPECTER endpoints — we don't yet)."""

import httpx

from app.external.http import RateLimiter, get_json
from app.external.models import SearchMethod, Work
from app.ir.models import ExternalSource

BASE_URL = "https://api.semanticscholar.org/graph/v1"
FIELDS = "title,year,authors,abstract,externalIds,url,venue"


def _to_work(item: dict) -> Work:
    authors = [a["name"] for a in item.get("authors", []) if a.get("name")]
    year = item.get("year")
    doi = (item.get("externalIds") or {}).get("DOI")
    csl: dict = {"type": "article-journal"}
    if item.get("title"):
        csl["title"] = item["title"]
    if authors:
        csl["author"] = [{"literal": name} for name in authors]
    if year:
        csl["issued"] = {"date-parts": [[year]]}
    if item.get("venue"):
        csl["container-title"] = item["venue"]
    if doi:
        csl["DOI"] = doi
    return Work(
        external_id=item["paperId"],
        source=ExternalSource.SEMANTIC_SCHOLAR,
        title=item.get("title") or "",
        authors=authors,
        year=year,
        url=item.get("url"),
        csl=csl,
        abstract=item.get("abstract"),
        method=SearchMethod.RELEVANCE,
    )


class SemanticScholarClient:
    def __init__(
        self,
        api_key: str,
        limiter: RateLimiter | None = None,
        base_url: str = BASE_URL,
        client: httpx.AsyncClient | None = None,
    ):
        self._api_key = api_key
        self._limiter = limiter or RateLimiter(rate_per_sec=1.0)  # S2: 1 req/s with key
        self._base_url = base_url
        self._client = client or httpx.AsyncClient(timeout=30)

    def _headers(self) -> dict:
        return {"x-api-key": self._api_key} if self._api_key else {}

    async def search(self, query: str, limit: int = 10) -> list[Work]:
        data = await get_json(
            self._client,
            f"{self._base_url}/paper/search",
            limiter=self._limiter,
            params={"query": query, "limit": limit, "fields": FIELDS},
            headers=self._headers(),
        )
        return [_to_work(item) for item in data.get("data", [])]

    async def fetch_by_id(self, external_id: str) -> Work | None:
        try:
            data = await get_json(
                self._client,
                f"{self._base_url}/paper/{external_id}",
                limiter=self._limiter,
                params={"fields": FIELDS},
                headers=self._headers(),
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        return _to_work(data)

    async def fetch_by_doi(self, doi: str) -> Work | None:
        try:
            data = await get_json(
                self._client,
                f"{self._base_url}/paper/DOI:{doi}",
                limiter=self._limiter,
                params={"fields": FIELDS},
                headers=self._headers(),
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        return _to_work(data)

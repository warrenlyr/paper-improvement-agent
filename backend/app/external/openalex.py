"""OpenAlex client (primary). Free API key required since Feb 2026.

Honesty: results carry method="keyword" — OpenAlex default search is
relevance-ranked keyword search, not semantic (DESIGN_DECISIONS §5.2).
Abstracts arrive as an inverted index and are reconstructed to plaintext.
"""

import httpx

from app.external.http import RateLimiter, get_json
from app.external.models import SearchMethod, Work
from app.ir.models import ExternalSource

BASE_URL = "https://api.openalex.org"


def reconstruct_abstract(inverted: dict[str, list[int]] | None) -> str | None:
    if not inverted:
        return None
    positions = sorted((p, word) for word, ps in inverted.items() for p in ps)
    return " ".join(word for _, word in positions) or None


def _to_work(item: dict) -> Work:
    authors = [
        a["author"]["display_name"]
        for a in item.get("authorships", [])
        if (a.get("author") or {}).get("display_name")
    ]
    year = item.get("publication_year")
    csl: dict = {"type": "article-journal"}
    if item.get("title"):
        csl["title"] = item["title"]
    if authors:
        csl["author"] = [{"literal": name} for name in authors]
    if year:
        csl["issued"] = {"date-parts": [[year]]}
    container = (item.get("primary_location") or {}).get("source") or {}
    if container.get("display_name"):
        csl["container-title"] = container["display_name"]
    if item.get("doi"):
        csl["DOI"] = item["doi"].removeprefix("https://doi.org/")
    return Work(
        external_id=item["id"],
        source=ExternalSource.OPENALEX,
        title=item.get("title") or "",
        authors=authors,
        year=year,
        url=item.get("doi") or item["id"],
        csl=csl,
        abstract=reconstruct_abstract(item.get("abstract_inverted_index")),
        method=SearchMethod.KEYWORD,
    )


class OpenAlexClient:
    def __init__(
        self,
        api_key: str,
        limiter: RateLimiter | None = None,
        base_url: str = BASE_URL,
        client: httpx.AsyncClient | None = None,
    ):
        self._api_key = api_key
        self._limiter = limiter or RateLimiter(rate_per_sec=5.0)
        self._base_url = base_url
        self._client = client or httpx.AsyncClient(timeout=30)

    def _params(self, **extra) -> dict:
        params = dict(extra)
        if self._api_key:
            params["api_key"] = self._api_key
        return params

    async def search(self, query: str, per_page: int = 10) -> list[Work]:
        data = await get_json(
            self._client,
            f"{self._base_url}/works",
            limiter=self._limiter,
            params=self._params(search=query, per_page=per_page),
        )
        return [_to_work(item) for item in data.get("results", [])]

    async def fetch_by_id(self, external_id: str) -> Work | None:
        short_id = external_id.rsplit("/", 1)[-1]  # accepts full OpenAlex URL or bare id
        try:
            data = await get_json(
                self._client,
                f"{self._base_url}/works/{short_id}",
                limiter=self._limiter,
                params=self._params(),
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
                f"{self._base_url}/works/doi:{doi}",
                limiter=self._limiter,
                params=self._params(),
            )
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                return None
            raise
        return _to_work(data)

"""fetch_work: by-id lookup through the WorkCache (SYSTEM_DESIGN §4.1).

Resolve already cached full Works (metadata + abstract) under their external
ids, so review's evidence fetches are usually cache hits; the live by-id fetch
covers evictions and records resolved in earlier runs.
"""

from app.external.models import Work
from app.ir.models import ExternalSource


async def fetch_work(
    external_id: str, source: ExternalSource | None, openalex, s2, work_cache
) -> Work | None:
    cached = work_cache.get(external_id)
    if cached is not None:
        return cached
    client = s2 if source == ExternalSource.SEMANTIC_SCHOLAR else openalex
    work = await client.fetch_by_id(external_id)
    if work is not None:
        work_cache.put(external_id, work)
    return work

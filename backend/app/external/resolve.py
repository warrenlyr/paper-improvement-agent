"""Resolve stage: match each parsed reference to a real external record.

DOI-exact first (OpenAlex primary, S2 secondary), else title search scored by
title similarity + year + first-author overlap. Fills Reference.resolution;
NEVER mutates ref.csl — canonical metadata lives in WorkCache rows keyed by
the matched external id. Unresolved is surfaced with its best score, not
hidden (DESIGN_DECISIONS §1.5, §7.5).
"""

import asyncio
from difflib import SequenceMatcher
from typing import Callable

from app.external.models import Work
from app.ir.models import Document, Reference, ResolutionStatus
from app.store.resolution_cache import ResolutionCache
from app.store.work_cache import WorkCache

RESOLVE_THRESHOLD = 0.7
DOI_CONFIDENCE = 0.95
MAX_CONCURRENT_RESOLVES = 8


def _norm(text: str) -> str:
    return " ".join(text.lower().split())


def reference_fingerprint(ref_csl: dict) -> str:
    """Stable identity for a parsed reference: normalized title|year|first-family."""
    title = _norm(ref_csl.get("title", ""))
    date_parts = (ref_csl.get("issued") or {}).get("date-parts") or [[None]]
    year = date_parts[0][0] if date_parts[0] else None
    families = [a.get("family", "") for a in ref_csl.get("author", []) if a.get("family")]
    first = families[0].lower() if families else ""
    return f"{title}|{year}|{first}"


def match_confidence(ref_csl: dict, work: Work) -> float:
    title_score = SequenceMatcher(
        None, _norm(ref_csl.get("title", "")), _norm(work.title)
    ).ratio()
    date_parts = (ref_csl.get("issued") or {}).get("date-parts") or [[None]]
    ref_year = date_parts[0][0] if date_parts[0] else None
    year_score = 1.0 if ref_year is not None and ref_year == work.year else 0.0
    families = [a.get("family", "") for a in ref_csl.get("author", []) if a.get("family")]
    author_score = 0.0
    if families and work.authors:
        first = families[0].lower()
        author_score = 1.0 if any(first in name.lower() for name in work.authors) else 0.0
    return round(0.6 * title_score + 0.2 * year_score + 0.2 * author_score, 3)


async def resolve_references(
    doc: Document,
    openalex,
    s2,
    work_cache: WorkCache,
    resolution_cache: ResolutionCache,
    progress_cb: Callable[[int, int], None] | None = None,
) -> None:
    total = len(doc.references)
    done = 0
    sem = asyncio.Semaphore(MAX_CONCURRENT_RESOLVES)

    async def worker(ref: Reference) -> None:
        nonlocal done
        if ref.parse_status != "parsed":
            ref.resolution.status = ResolutionStatus.UNRESOLVED
        else:
            try:
                async with sem:
                    await _resolve_one(ref, openalex, s2, work_cache, resolution_cache)
            except Exception:  # noqa: BLE001 — one bad ref must not abort the rest
                ref.resolution.status = ResolutionStatus.UNRESOLVED
        done += 1
        if progress_cb is not None:
            progress_cb(done, total)

    await asyncio.gather(*(worker(ref) for ref in doc.references))


async def _resolve_one(
    ref: Reference, openalex, s2, work_cache: WorkCache, resolution_cache: ResolutionCache
) -> None:
    doi = ref.csl.get("DOI")
    if doi:
        work = await _by_doi(doi, openalex, s2, work_cache)
        if work is not None:
            _fill(ref, work, DOI_CONFIDENCE)
            return

    title = ref.csl.get("title")
    if not title:
        ref.resolution.status = ResolutionStatus.UNRESOLVED
        return

    fingerprint = reference_fingerprint(ref.csl)
    cached = resolution_cache.get(fingerprint)
    if cached is not None:
        if cached.external_id is None:
            ref.resolution.status = ResolutionStatus.UNRESOLVED
            ref.resolution.match_confidence = cached.match_confidence
            return
        work = work_cache.get(cached.external_id)
        if work is not None:
            _fill(ref, work, cached.match_confidence or RESOLVE_THRESHOLD)
            return
        # cached id but work evicted/missing: fall through to live search

    best: Work | None = None
    best_score = 0.0
    for client in (openalex, s2):
        for work in await client.search(title):
            score = match_confidence(ref.csl, work)
            if score > best_score:
                best, best_score = work, score
        if best_score >= RESOLVE_THRESHOLD:
            break  # primary already found a confident match

    if best is not None and best_score >= RESOLVE_THRESHOLD:
        work_cache.put(best.external_id, best)
        resolution_cache.put(fingerprint, best.external_id, best_score)
        _fill(ref, best, best_score)
    else:
        ref.resolution.status = ResolutionStatus.UNRESOLVED
        ref.resolution.match_confidence = round(best_score, 3) if best is not None else None
        resolution_cache.put(fingerprint, None, round(best_score, 3) if best is not None else None)


async def _by_doi(doi: str, openalex, s2, work_cache: WorkCache) -> Work | None:
    doi = doi.removeprefix("https://doi.org/").removeprefix("http://doi.org/")
    key = f"doi:{doi.lower()}"
    cached = work_cache.get(key)
    if cached is not None:
        return cached
    work = await openalex.fetch_by_doi(doi) or await s2.fetch_by_doi(doi)
    if work is not None:
        work_cache.put(key, work)
        work_cache.put(work.external_id, work)
    return work


def _fill(ref: Reference, work: Work, confidence: float) -> None:
    ref.resolution.status = ResolutionStatus.RESOLVED
    ref.resolution.source = work.source
    ref.resolution.matched_id = work.external_id
    ref.resolution.url = work.url
    ref.resolution.match_confidence = confidence

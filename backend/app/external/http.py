"""Shared HTTP plumbing for external academic APIs.

Client-side throttling (token bucket, capacity 1) + bounded retry with
exponential backoff on 429/5xx (DESIGN_DECISIONS §5). Injectable clock/sleep
keep the tests instant and deterministic.
"""

import asyncio
import time

import httpx


class RetryBudgetExceeded(Exception):
    """The API kept rate-limiting/erroring after all retries."""


class RateLimiter:
    """Spaces calls at least 1/rate_per_sec apart (token bucket, capacity 1)."""

    def __init__(self, rate_per_sec: float, clock=time.monotonic, sleep=asyncio.sleep):
        self._interval = 1.0 / rate_per_sec
        self._clock = clock
        self._sleep = sleep
        self._next_at: float | None = None
        self._lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self._lock:
            now = self._clock()
            if self._next_at is not None and now < self._next_at:
                await self._sleep(self._next_at - now)
                now = self._next_at
            self._next_at = now + self._interval


RETRIABLE_STATUSES = {429, 500, 502, 503, 504}


async def get_json(
    client: httpx.AsyncClient,
    url: str,
    *,
    limiter: RateLimiter,
    params: dict | None = None,
    headers: dict | None = None,
    retries: int = 3,
    sleep=asyncio.sleep,
) -> dict:
    """GET a JSON document, throttled, with bounded backoff on 429/5xx."""
    for attempt in range(retries + 1):
        await limiter.acquire()
        resp = await client.get(url, params=params, headers=headers)
        if resp.status_code in RETRIABLE_STATUSES:
            if attempt == retries:
                break
            await sleep(0.5 * (2**attempt))
            continue
        resp.raise_for_status()
        return resp.json()
    raise RetryBudgetExceeded(f"{url} still failing after {retries} retries")

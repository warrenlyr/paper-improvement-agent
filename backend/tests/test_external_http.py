import httpx
import pytest
import respx
from httpx import Response

from app.external.http import RateLimiter, RetryBudgetExceeded, get_json


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


async def test_rate_limiter_spaces_calls():
    clock = FakeClock()
    limiter = RateLimiter(rate_per_sec=1.0, clock=clock, sleep=clock.sleep)
    await limiter.acquire()  # first call: no wait
    await limiter.acquire()  # second call: must wait ~1s
    await limiter.acquire()
    assert clock.sleeps == [pytest.approx(1.0), pytest.approx(1.0)]


@respx.mock
async def test_get_json_retries_on_429_then_succeeds():
    route = respx.get("http://api.test/works").mock(
        side_effect=[Response(429), Response(200, json={"ok": True})]
    )
    clock = FakeClock()
    limiter = RateLimiter(rate_per_sec=100.0, clock=clock, sleep=clock.sleep)
    async with httpx.AsyncClient() as client:
        data = await get_json(
            client, "http://api.test/works", limiter=limiter, sleep=clock.sleep
        )
    assert data == {"ok": True}
    assert route.call_count == 2
    assert any(s >= 0.5 for s in clock.sleeps)  # backoff happened


@respx.mock
async def test_get_json_gives_up_after_retries():
    respx.get("http://api.test/works").mock(return_value=Response(429))
    clock = FakeClock()
    limiter = RateLimiter(rate_per_sec=100.0, clock=clock, sleep=clock.sleep)
    async with httpx.AsyncClient() as client:
        with pytest.raises(RetryBudgetExceeded):
            await get_json(
                client, "http://api.test/works", limiter=limiter, sleep=clock.sleep
            )


@respx.mock
async def test_get_json_raises_for_http_error_status():
    respx.get("http://api.test/works").mock(return_value=Response(404))
    clock = FakeClock()
    limiter = RateLimiter(rate_per_sec=100.0, clock=clock, sleep=clock.sleep)
    async with httpx.AsyncClient() as client:
        with pytest.raises(httpx.HTTPStatusError):
            await get_json(
                client, "http://api.test/works", limiter=limiter, sleep=clock.sleep
            )

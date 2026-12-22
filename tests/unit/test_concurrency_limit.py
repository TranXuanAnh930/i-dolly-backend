import asyncio

import httpx
import pytest

from app.middleware.concurrency_limit import ConcurrencyLimitMiddleware

# ───────────────────────────────────────────────────────────────
# Admission control (docs/bugs.md #38): at most `limit` requests are inside the app at once; the
# rest wait without holding anything, and get 503 server_busy if they wait longer than
# `queue_timeout`. Driven with httpx's ASGI transport, no server.
# ───────────────────────────────────────────────────────────────


class SlowApp:
    """An ASGI app that records how many requests are inside it at the same time."""

    def __init__(self, delay: float = 0.05, fail_on: str | None = None):
        self.delay = delay
        self.fail_on = fail_on
        self.inside = 0
        self.peak = 0

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return
        self.inside += 1
        self.peak = max(self.peak, self.inside)
        try:
            await asyncio.sleep(self.delay)
            if scope["path"] == self.fail_on:
                raise RuntimeError("handler failed")
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"ok"})
        finally:
            self.inside -= 1


def client_for(app):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test")


async def burst(app, n, path="/work"):
    async with client_for(app) as client:
        return await asyncio.gather(*(client.get(path) for _ in range(n)))


def test_never_more_than_the_limit_inside_and_everyone_is_served():
    inner = SlowApp(delay=0.02)
    app = ConcurrencyLimitMiddleware(inner, limit=3, queue_timeout=5)

    responses = asyncio.run(burst(app, 20))

    assert [r.status_code for r in responses] == [200] * 20  # the extra 17 queued, none rejected
    assert inner.peak == 3


def test_a_request_that_waits_too_long_gets_a_fast_503_with_a_code():
    inner = SlowApp(delay=0.5)
    app = ConcurrencyLimitMiddleware(inner, limit=1, queue_timeout=0.1)

    responses = asyncio.run(burst(app, 3))

    statuses = sorted(r.status_code for r in responses)
    assert statuses == [200, 503, 503]
    busy = next(r for r in responses if r.status_code == 503)
    assert busy.json() == {"detail": "The server is busy. Please try again in a moment.", "code": "server_busy"}
    assert busy.headers["retry-after"] == "1"


def test_exempt_paths_skip_the_queue():
    inner = SlowApp(delay=0.3)
    app = ConcurrencyLimitMiddleware(inner, limit=1, queue_timeout=0.05, exempt_paths=frozenset({"/"}))

    async def scenario():
        async with client_for(app) as client:
            busy = asyncio.create_task(client.get("/work"))
            await asyncio.sleep(0.05)
            health = await client.get("/")  # would wait (and 503) if it shared the queue
            await busy
            return health

    assert asyncio.run(scenario()).status_code == 200


def test_a_failing_request_gives_its_slot_back():
    inner = SlowApp(delay=0.01, fail_on="/boom")
    app = ConcurrencyLimitMiddleware(inner, limit=1, queue_timeout=0.5)

    async def scenario():
        async with client_for(app) as client:
            failed = await client.get("/boom")
            after = await client.get("/work")
            return failed, after

    failed, after = asyncio.run(scenario())
    assert failed.status_code == 500
    assert after.status_code == 200  # the slot wasn't leaked by the exception


def test_non_http_traffic_passes_straight_through():
    calls = []

    async def inner(scope, receive, send):
        calls.append(scope["type"])

    app = ConcurrencyLimitMiddleware(inner, limit=1, queue_timeout=0.01)
    asyncio.run(app({"type": "lifespan"}, None, None))
    assert calls == ["lifespan"]


def test_the_app_is_wired_with_the_limit_below_the_thread_count():
    import anyio

    from app.config.settings import settings
    from main import app

    [entry] = [m for m in app.user_middleware if m.cls is ConcurrencyLimitMiddleware]
    assert entry.kwargs["limit"] == settings.MAX_CONCURRENT_REQUESTS
    assert entry.kwargs["exempt_paths"] == frozenset({"/"})

    async def threads():
        return anyio.to_thread.current_default_thread_limiter().total_tokens

    assert settings.MAX_CONCURRENT_REQUESTS < asyncio.run(threads())


@pytest.mark.parametrize("limit", [1, 5])
def test_the_cap_holds_for_any_limit(limit):
    inner = SlowApp(delay=0.01)
    asyncio.run(burst(ConcurrencyLimitMiddleware(inner, limit=limit, queue_timeout=5), 15))
    assert inner.peak == limit

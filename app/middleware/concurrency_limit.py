"""Admission control: cap the number of requests the app works on at once.

Every route and dependency here is synchronous, so FastAPI runs each one as a separate hop on its
worker-thread pool (40 threads), and a request's database session keeps its pooled connection
across those hops. With threads + pool connections or more requests in flight, every thread can
end up waiting for a connection held by a request that is itself waiting for a thread: nothing
moves until the pool times out (docs/bugs.md #38). Keeping in-flight requests below the thread
count makes that impossible — a request holding a connection always finds a free thread — so a
spike queues here briefly instead of stalling the whole API.
"""
import asyncio
import logging

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

logger = logging.getLogger(__name__)


class ConcurrencyLimitMiddleware:
    def __init__(self, app: ASGIApp, limit: int, queue_timeout: float, exempt_paths: frozenset[str] = frozenset()) -> None:
        self.app = app
        self.limit = limit
        self.queue_timeout = queue_timeout
        self.exempt_paths = exempt_paths
        self._slots: asyncio.Semaphore | None = None  # created on first use, inside the event loop

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in self.exempt_paths:
            await self.app(scope, receive, send)
            return
        if self._slots is None:
            self._slots = asyncio.Semaphore(self.limit)
        try:
            # Waiting here holds no thread and no database connection.
            await asyncio.wait_for(self._slots.acquire(), timeout=self.queue_timeout)
        except asyncio.TimeoutError:
            logger.warning("server busy: %s %s waited %.1fs for one of %d slots",
                           scope.get("method"), scope["path"], self.queue_timeout, self.limit)
            response = JSONResponse(
                status_code=503,
                content={"detail": "The server is busy. Please try again in a moment.", "code": "server_busy"},
                headers={"Retry-After": "1"},
            )
            await response(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        finally:
            self._slots.release()

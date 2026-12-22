import logging
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from pathlib import Path

import anyio
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app import __version__
from app.config.log_config import configure_logging
from app.config.settings import settings
from app.db.session import session as SessionLocal
from app.exception.handlers import UnhandledErrorMiddleware, register_exception_handlers
from app.middleware.concurrency_limit import ConcurrencyLimitMiddleware
from app.router.analytics.analytics import router as analytics_router
from app.router.events.concert import router as concert_router
from app.router.events.direct_sale_campaign import router as direct_sale_campaign_router
from app.router.events.lottery_campaign import router as lottery_campaign_router
from app.router.events.lottery_entry import router as lottery_entry_router
from app.router.events.lottery_preference import router as lottery_preference_router
from app.router.events.ticket import router as ticket_router
from app.router.events.ticket_type import router as ticket_type_router
from app.router.events.venue import router as venue_router
from app.router.identity.admin_users import router as admin_users_router
from app.router.identity.auth import router as auth_router
from app.router.identity.company_team import router as company_team_router
from app.router.identity.invitations import router as invitations_router
from app.router.identity.user import router as user_router
from app.router.marketplace.album_detail import router as album_detail_router
from app.router.marketplace.cart import router as cart_router
from app.router.marketplace.category import router as category_router
from app.router.marketplace.genre import router as genre_router
from app.router.marketplace.merch_detail import router as merch_detail_router
from app.router.marketplace.order import router as order_router
from app.router.marketplace.payment import router as payment_router
from app.router.marketplace.products import router as product_router
from app.router.marketplace.shipping import router as shipping_router
from app.router.shared.audit import router as audit_router
from app.router.shared.inquiry import router as inquiry_router
from app.router.shared.notification import router as notification_router
from app.router.talent.group import router as group_router
from app.router.talent.idol import router as idol_router
from app.router.talent.idol_color import router as idol_color_router
from app.router.talent.management_company import router as management_company_router
from app.router.talent.position import router as position_router
from app.services.identity.auth_service import AuthService

configure_logging()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    threads = anyio.to_thread.current_default_thread_limiter().total_tokens
    if settings.MAX_CONCURRENT_REQUESTS >= threads:
        logger.warning("MAX_CONCURRENT_REQUESTS=%d is not below the %d worker threads: a burst can stall the API "
                       "(docs/bugs.md #38)", settings.MAX_CONCURRENT_REQUESTS, threads)
    # Startup: delete expired and revoked refresh tokens.
    db = SessionLocal()
    try:
        AuthService.cleanup_expired_tokens(db)
    finally:
        db.close()
    yield

app = FastAPI(title="i-dolly-backend", version=__version__, lifespan=lifespan)
register_exception_handlers(app)

origins = [origin.strip() for origin in settings.CORS_ORIGINS.split(",") if origin.strip()]

# Innermost: caps in-flight requests below the worker-thread count (docs/bugs.md #38). The health
# check is exempt so a busy-but-healthy instance isn't restarted by the platform.
app.add_middleware(
    ConcurrencyLimitMiddleware,
    limit=settings.MAX_CONCURRENT_REQUESTS,
    queue_timeout=settings.REQUEST_QUEUE_TIMEOUT_SECONDS,
    exempt_paths=frozenset({"/"}),
)
# Added before CORSMiddleware so CORS wraps it and unexpected 500s still carry CORS headers.
app.add_middleware(UnhandledErrorMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serves uploaded images when STORAGE_BACKEND=local; S3 URLs point at the bucket directly.
if settings.STORAGE_BACKEND == "local":
    Path(settings.LOCAL_UPLOAD_DIR).mkdir(parents=True, exist_ok=True)
    app.mount(settings.LOCAL_UPLOAD_URL_PREFIX, StaticFiles(directory=settings.LOCAL_UPLOAD_DIR), name="uploads")


@app.get("/")
def root() -> dict[str, str]:
    return {
        "message" : "i-dolly-backend is live",
        "version" : __version__,
        "docs" : "/docs"
    }

app.include_router(product_router)
app.include_router(auth_router)
app.include_router(user_router)
app.include_router(company_team_router)
app.include_router(invitations_router)
app.include_router(admin_users_router)
app.include_router(category_router)
app.include_router(cart_router)
app.include_router(shipping_router)
app.include_router(order_router)
app.include_router(payment_router)
app.include_router(management_company_router)
app.include_router(idol_color_router)
app.include_router(position_router)
app.include_router(group_router)
app.include_router(idol_router)
app.include_router(venue_router)
app.include_router(concert_router)
app.include_router(ticket_type_router)
app.include_router(direct_sale_campaign_router)
app.include_router(lottery_preference_router)
app.include_router(lottery_campaign_router)
app.include_router(lottery_entry_router)
app.include_router(ticket_router)
app.include_router(album_detail_router)
app.include_router(genre_router)
app.include_router(merch_detail_router)
app.include_router(notification_router)
app.include_router(inquiry_router)
app.include_router(audit_router)
app.include_router(analytics_router)

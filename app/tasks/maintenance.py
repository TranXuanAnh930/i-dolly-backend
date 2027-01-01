import logging

# Registers every model with SQLAlchemy; this worker doesn't import the routers that normally do.
import app.db.base  # noqa: F401
from app.celery_app import celery_app
from app.config.settings import settings
from app.db.session import session
from app.services.events.concert_service import ConcertService
from app.services.events.demo_schedule_service import DemoScheduleService
from app.services.events.lottery_expiry_service import LotteryExpiryService
from app.services.shared.audit import AuditService

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.maintenance.expire_unpaid_lottery_wins")
def expire_unpaid_lottery_wins() -> dict:
    db = session()
    try:
        result = LotteryExpiryService.sweep(db)
        return {"expired_tickets": result.expired_tickets, "cancelled_payments": result.cancelled_payments,
                "skipped_tickets": result.skipped_tickets}
    finally:
        db.close()


@celery_app.task(name="app.tasks.maintenance.prune_audit_events")
def prune_audit_events() -> int:
    db = session()
    try:
        return AuditService.prune(db)
    finally:
        db.close()


@celery_app.task(name="app.tasks.maintenance.complete_past_concerts")
def complete_past_concerts() -> int:
    db = session()
    try:
        return len(ConcertService.complete_past_concerts(db))
    finally:
        db.close()


@celery_app.task(name="app.tasks.maintenance.schedule_demo_shows")
def schedule_demo_shows() -> int:
    if not settings.DEMO_AUTO_SCHEDULE:
        return 0
    db = session()
    try:
        return len(DemoScheduleService.schedule_next_shows(db))
    finally:
        db.close()

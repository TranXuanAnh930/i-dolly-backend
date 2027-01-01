import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.cache.invalidation import CacheInvalidation
from app.db.models.events import (
    Concert,
    ConcertPerformer,
    DirectSaleCampaign,
    LotteryCampaign,
    TicketType,
)
from app.db.models.talent import ManagementCompany
from app.schema.events.concert import ConcertStatus
from app.schema.events.ticket_type import SaleMethod

logger = logging.getLogger(__name__)

# The seeded companies (scripts/seed.py, seed_ja.py). `.example` is a reserved domain, so a real
# company can't match.
DEMO_COMPANY_EMAILS = (
    "contact@nova-entertainment.example",
    "contact@starlight-media.example",
    "contact@kuroyuri-records.example",
)
_WEEKS_AHEAD = range(5, 11)
_MIN_GAP = timedelta(days=3)
_LOTTERY_CLOSES_BEFORE = timedelta(days=10)
_LOCK_KEY = 46_470_001  # arbitrary; only this job takes it


class DemoScheduleService:
    """Keeps the demo's event list current: a demo concert that is over gets a new show with the
    same title, on sale straight away.

    Each new show is a new concert. The old one keeps its date, tickets, draw and analytics, and a
    fan who went to it can buy again.
    """

    @staticmethod
    def schedule_next_shows(db: Session, now: datetime | None = None) -> list[uuid.UUID]:
        """Returns the new concerts' ids. Safe to run twice, also at the same time: the second run
        waits for the first and then finds every title scheduled."""
        now = now or datetime.now(timezone.utc)
        db.execute(select(func.pg_advisory_xact_lock(_LOCK_KEY)))

        demo_concerts = (
            db.query(Concert)
            .join(ManagementCompany, Concert.company_id == ManagementCompany.id)
            .filter(ManagementCompany.contact_email.in_(DEMO_COMPANY_EMAILS))
            .options(selectinload(Concert.ticket_types), selectinload(Concert.performers))
            .order_by(Concert.event_datetime)
            .all()
        )
        # Ordered by date, so the last one per title wins. A cancelled upcoming show still counts:
        # cancelling one from the console doesn't bring it straight back.
        latest = {(concert.company_id, concert.title): concert for concert in demo_concerts}
        taken = [concert.event_datetime for concert in latest.values() if concert.event_datetime > now]

        created = []
        for concert in latest.values():
            # Lottery-only concerts are the seed's draw exercises, not repeated.
            if concert.event_datetime > now or not any(t.sale_method == SaleMethod.direct for t in concert.ticket_types):
                continue
            starts_at = DemoScheduleService._next_date(concert.event_datetime, now, taken)
            taken.append(starts_at)
            created.append(DemoScheduleService._copy(db, concert, starts_at, now))
        new_ids = [concert.id for concert in created]
        db.commit()

        if new_ids:
            CacheInvalidation.delete_cached_events_page()
            CacheInvalidation.delete_cached_manager_events_page()
            CacheInvalidation.delete_cached_group_details()
            logger.info("scheduled %d new demo show(s)", len(new_ids))
        return new_ids

    @staticmethod
    def _next_date(previous: datetime, now: datetime, taken: list[datetime]) -> datetime:
        """The same time of day, in the first week ahead with no other demo show near it, so the
        shows don't all end together."""
        today = previous.replace(year=now.year, month=now.month, day=now.day)
        options = [today + timedelta(weeks=weeks) for weeks in _WEEKS_AHEAD]
        return next((day for day in options if all(abs(day - other) >= _MIN_GAP for other in taken)), options[-1])

    @staticmethod
    def _copy(db: Session, source: Concert, starts_at: datetime, now: datetime) -> Concert:
        doors_before = source.event_datetime - source.doors_open_at if source.doors_open_at else None
        concert = Concert(
            company_id=source.company_id, venue_id=source.venue_id, title=source.title,
            description=source.description, capacity=source.capacity, event_datetime=starts_at,
            doors_open_at=starts_at - doors_before if doors_before is not None else None,
            status=ConcertStatus.on_sale,
        )
        db.add(concert)
        db.flush()
        for performer in source.performers:
            db.add(ConcertPerformer(concert_id=concert.id, idol_id=performer.idol_id, group_id=performer.group_id))
        for tier in source.ticket_types:
            copy = TicketType(
                concert_id=concert.id, tier=tier.tier, price=tier.price,
                total_quantity=tier.total_quantity, sale_method=tier.sale_method,
            )
            db.add(copy)
            db.flush()
            if tier.sale_method == SaleMethod.direct:
                db.add(DirectSaleCampaign(ticket_type_id=copy.id, sale_start_at=now, sale_end_at=starts_at))
            else:
                db.add(LotteryCampaign(
                    ticket_type_id=copy.id, entry_start_at=now, entry_end_at=starts_at - _LOTTERY_CLOSES_BEFORE,
                ))
        db.flush()
        return concert

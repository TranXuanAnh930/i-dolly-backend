import logging
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.db.models.shared import DomainEvent
from app.services.analytics.domain_events import (
    LOTTERY_ENTRY_CREATED,
    LOTTERY_ENTRY_DECIDED,
    ORDER_CONFIRMED,
    TICKET_PAID,
)

logger = logging.getLogger(__name__)

JST = ZoneInfo("Asia/Tokyo")

# Each statement adds the event's contribution to one fact row, creating the row on first use.
_UPSERT_SALES = text("""
    INSERT INTO analytics.fact_sales_by_concert (concert_id, day, sale_method, tickets_sold, revenue)
    VALUES (:concert_id, :day, :sale_method, 1, :amount)
    ON CONFLICT (concert_id, day, sale_method) DO UPDATE SET
        tickets_sold = analytics.fact_sales_by_concert.tickets_sold + 1,
        revenue = analytics.fact_sales_by_concert.revenue + EXCLUDED.revenue
""")
_UPSERT_LOTTERY = text("""
    INSERT INTO analytics.fact_lottery_conversion (concert_id, entries, wins, losses, paid_wins)
    VALUES (:concert_id, :entries, :wins, :losses, :paid_wins)
    ON CONFLICT (concert_id) DO UPDATE SET
        entries = analytics.fact_lottery_conversion.entries + EXCLUDED.entries,
        wins = analytics.fact_lottery_conversion.wins + EXCLUDED.wins,
        losses = analytics.fact_lottery_conversion.losses + EXCLUDED.losses,
        paid_wins = analytics.fact_lottery_conversion.paid_wins + EXCLUDED.paid_wins
""")
_UPSERT_FAN = text("""
    INSERT INTO analytics.fact_fan_activity (user_id, day, tickets_bought, lottery_entries, orders, spend)
    VALUES (:user_id, :day, :tickets, :entries, :orders, :spend)
    ON CONFLICT (user_id, day) DO UPDATE SET
        tickets_bought = analytics.fact_fan_activity.tickets_bought + EXCLUDED.tickets_bought,
        lottery_entries = analytics.fact_fan_activity.lottery_entries + EXCLUDED.lottery_entries,
        orders = analytics.fact_fan_activity.orders + EXCLUDED.orders,
        spend = analytics.fact_fan_activity.spend + EXCLUDED.spend
""")


def _fan(db: Session, user_id: str, day: date, tickets: int = 0, entries: int = 0, orders: int = 0, spend: int = 0) -> None:
    db.execute(_UPSERT_FAN, {"user_id": user_id, "day": day, "tickets": tickets, "entries": entries,
                             "orders": orders, "spend": spend})


def _lottery(db: Session, concert_id: str, entries: int = 0, wins: int = 0, losses: int = 0, paid_wins: int = 0) -> None:
    db.execute(_UPSERT_LOTTERY, {"concert_id": concert_id, "entries": entries, "wins": wins,
                                 "losses": losses, "paid_wins": paid_wins})


def apply_event(db: Session, event: DomainEvent) -> bool:
    """Add one event to the facts. Returns False for an event type the facts don't use."""
    p = event.payload
    day = event.occurred_at.astimezone(JST).date()
    if event.event_type == TICKET_PAID:
        db.execute(_UPSERT_SALES, {"concert_id": p["concert_id"], "day": day, "sale_method": p["sale_method"],
                                   "amount": p["amount"]})
        _fan(db, p["user_id"], day, tickets=1, spend=p["amount"])
        if p["sale_method"] == "lottery":
            _lottery(db, p["concert_id"], paid_wins=1)
    elif event.event_type == ORDER_CONFIRMED:
        _fan(db, p["user_id"], day, orders=1, spend=p["amount"])
    elif event.event_type == LOTTERY_ENTRY_CREATED:
        _lottery(db, p["concert_id"], entries=1)
        _fan(db, p["user_id"], day, entries=1)
    elif event.event_type == LOTTERY_ENTRY_DECIDED:
        won = p["result"] == "won"
        _lottery(db, p["concert_id"], wins=int(won), losses=int(not won))
    else:
        return False
    return True


class AnalyticsEtl:
    """Moves events from the outbox into the facts, incrementally.

    A batch is claimed with FOR UPDATE SKIP LOCKED, applied, and marked processed in ONE
    transaction: an event is counted exactly once even if the task runs twice at the same time or
    dies halfway (the rollback undoes the facts and leaves the events unprocessed)."""

    @staticmethod
    def run(db: Session, batch_size: int = 500, max_batches: int = 100) -> int:
        processed = 0
        for _ in range(max_batches):
            events = (
                db.query(DomainEvent)
                .filter(DomainEvent.processed_at.is_(None))
                .order_by(DomainEvent.id)
                .with_for_update(skip_locked=True)
                .limit(batch_size)
                .all()
            )
            if not events:
                break
            now = datetime.now(timezone.utc)
            for event in events:
                if not apply_event(db, event):
                    logger.warning("analytics ETL: no handler for event type %s (id %s)", event.event_type, event.id)
                event.processed_at = now
            db.commit()
            processed += len(events)
        if processed:
            logger.info("analytics ETL: applied %d events", processed)
        return processed

    @staticmethod
    def rebuild(db: Session) -> int:
        """Recompute every fact from the whole outbox, e.g. after a fact definition changes.
        Takes a lock on the facts so a scheduled run can't interleave."""
        db.execute(text("LOCK TABLE analytics.fact_sales_by_concert, analytics.fact_lottery_conversion, "
                        "analytics.fact_fan_activity IN ACCESS EXCLUSIVE MODE"))
        db.execute(text("TRUNCATE analytics.fact_sales_by_concert, analytics.fact_lottery_conversion, "
                        "analytics.fact_fan_activity"))
        db.execute(text("UPDATE domain_events SET processed_at = NULL"))
        db.commit()
        return AnalyticsEtl.run(db)

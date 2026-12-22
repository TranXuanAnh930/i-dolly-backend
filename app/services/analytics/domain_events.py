import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.db.models.events import LotteryEntry, Ticket, TicketType
from app.db.models.marketplace import Order
from app.db.models.shared import DomainEvent

TICKET_PAID = "ticket.paid"
ORDER_CONFIRMED = "order.confirmed"
LOTTERY_ENTRY_CREATED = "lottery.entry_created"
LOTTERY_ENTRY_DECIDED = "lottery.entry_decided"


def _record(db: Session, event_type: str, aggregate_id: uuid.UUID, payload: dict) -> DomainEvent:
    # Added to the caller's session: it commits with the business change or not at all.
    event = DomainEvent(event_type=event_type, aggregate_id=aggregate_id, payload=payload,
                        occurred_at=datetime.now(timezone.utc))
    db.add(event)
    return event


class DomainEvents:
    """Writers for the analytics outbox. Each payload carries what the facts need, so the ETL
    never reads OLTP rows that may have changed or gone since."""

    @staticmethod
    def ticket_paid(db: Session, ticket: Ticket, ticket_type: TicketType, amount: int) -> DomainEvent:
        return _record(db, TICKET_PAID, ticket.id, {
            "user_id": str(ticket.user_id),
            "concert_id": str(ticket_type.concert_id),
            "ticket_type_id": str(ticket_type.id),
            "sale_method": getattr(ticket_type.sale_method, "value", ticket_type.sale_method),
            "amount": int(amount),
        })

    @staticmethod
    def order_confirmed(db: Session, order: Order, amount: int) -> DomainEvent:
        # No line items: at checkout they're not flushed yet (autoflush is off), and flushing here
        # would fire the resale-cap trigger outside flush_or_raise. No fact needs them yet.
        return _record(db, ORDER_CONFIRMED, order.id, {"user_id": str(order.user_id), "amount": int(amount)})

    @staticmethod
    def lottery_entry_created(db: Session, entry: LotteryEntry, concert_id: uuid.UUID) -> DomainEvent:
        return _record(db, LOTTERY_ENTRY_CREATED, entry.id, {
            "user_id": str(entry.user_id), "campaign_id": str(entry.campaign_id), "concert_id": str(concert_id),
        })

    @staticmethod
    def lottery_entry_decided(db: Session, entry: LotteryEntry, concert_id: uuid.UUID) -> DomainEvent:
        return _record(db, LOTTERY_ENTRY_DECIDED, entry.id, {
            "user_id": str(entry.user_id), "campaign_id": str(entry.campaign_id), "concert_id": str(concert_id),
            "result": entry.status.value,  # won | lost
        })

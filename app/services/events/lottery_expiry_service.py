import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.cache.invalidation import CacheInvalidation
from app.db.models.events import Ticket, TicketType
from app.db.models.marketplace import Payment
from app.exception.db_triggers import commit_or_raise
from app.schema.events.ticket import TicketStatus
from app.schema.events.ticket_type import SaleMethod
from app.schema.marketplace import PaymentStatus

logger = logging.getLogger(__name__)


@dataclass
class SweepResult:
    expired_tickets: int = 0
    cancelled_payments: int = 0
    skipped_tickets: int = 0
    concert_ids: set[uuid.UUID] = field(default_factory=set)


class LotteryExpiryService:
    """Unpaid lottery wins past their payment deadline give their seat back.

    The draw counts a winner's seat in `ticket_types.sold_quantity` and gives the ticket a
    `payment_deadline_at`. Three paths can expire it: the fan paying too late
    (`TicketService.checkout_won_ticket`), a PayPal capture arriving too late
    (`PaypalCaptureService.finalize`), and the scheduled sweep below. All three use
    `expire_win`, and all three only act on a ticket still `pending_payment` under a row lock, so a
    seat is released exactly once whichever runs first.
    """

    @staticmethod
    def is_past_deadline(ticket: Ticket, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        return ticket.payment_deadline_at is not None and ticket.payment_deadline_at < now

    @staticmethod
    def expire_win(ticket: Ticket, ticket_type: TicketType) -> None:
        """Expire an unpaid win and release its seat. The caller holds row locks on both and
        commits."""
        ticket.status = TicketStatus.expired
        ticket_type.sold_quantity -= 1

    @staticmethod
    def sweep(db: Session, now: datetime | None = None, batch_size: int = 200) -> SweepResult:
        """Expire every overdue unpaid lottery win, then cancel pending payments left on expired
        tickets. One short transaction per ticket. Safe to run concurrently with payments and with
        itself: rows another transaction holds are skipped and picked up on the next run."""
        now = now or datetime.now(timezone.utc)
        result = SweepResult()

        overdue_ids = [
            row[0] for row in
            db.query(Ticket.id)
            .join(TicketType, Ticket.ticket_type_id == TicketType.id)
            .filter(
                Ticket.status == TicketStatus.pending_payment,
                Ticket.payment_deadline_at < now,
                TicketType.sale_method == SaleMethod.lottery,
            )
            .order_by(Ticket.payment_deadline_at)
            .limit(batch_size)
            .all()
        ]
        for ticket_id in overdue_ids:
            if LotteryExpiryService._expire_one(db, ticket_id, now, result):
                result.expired_tickets += 1
            else:
                result.skipped_tickets += 1

        result.cancelled_payments += LotteryExpiryService._cancel_leftover_payments(db, batch_size)

        for concert_id in result.concert_ids:
            try:
                CacheInvalidation.delete_cached_concert_detail(concert_id)
            except Exception:
                logger.exception("lottery sweep: cache invalidation failed for concert %s", concert_id)
        if result.expired_tickets or result.cancelled_payments:
            logger.info("lottery sweep: expired %d tickets, cancelled %d payments, skipped %d",
                        result.expired_tickets, result.cancelled_payments, result.skipped_tickets)
        return result

    @staticmethod
    def _expire_one(db: Session, ticket_id: uuid.UUID, now: datetime, result: SweepResult) -> bool:
        # Lock order is the one every payment path uses: payment -> ticket -> ticket_type.
        pending = db.query(Payment).filter(Payment.ticket_id == ticket_id, Payment.status == PaymentStatus.pending)
        locked_payments = pending.with_for_update(skip_locked=True).all()
        if len(locked_payments) != pending.count():
            # A capture or checkout holds one of this ticket's payments: leave it to that path.
            db.rollback()
            return False
        if any(payment.capture_in_progress for payment in locked_payments):
            # PayPal may have the money: only its answer decides this ticket.
            db.rollback()
            return False

        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).with_for_update(skip_locked=True).first()
        if not ticket or ticket.status != TicketStatus.pending_payment or not LotteryExpiryService.is_past_deadline(ticket, now):
            db.rollback()  # paid, expired or moved meanwhile
            return False
        ticket_type = db.query(TicketType).filter(TicketType.id == ticket.ticket_type_id).with_for_update().one()

        LotteryExpiryService.expire_win(ticket, ticket_type)
        for payment in locked_payments:
            payment.status = PaymentStatus.cancelled
        result.cancelled_payments += len(locked_payments)
        result.concert_ids.add(ticket_type.concert_id)
        commit_or_raise(db)
        return True

    @staticmethod
    def _cancel_leftover_payments(db: Session, batch_size: int) -> int:
        """A ticket expired by `checkout_won_ticket` can still have a pending PayPal payment from an
        earlier attempt; nothing would ever end it. No money moved, since a capture only happens
        while the ticket is payable."""
        payments = (
            db.query(Payment)
            .join(Ticket, Payment.ticket_id == Ticket.id)
            .filter(Payment.status == PaymentStatus.pending, Payment.capture_started_at.is_(None),
                    Ticket.status == TicketStatus.expired)
            .with_for_update(of=Payment, skip_locked=True)
            .limit(batch_size)
            .all()
        )
        for payment in payments:
            payment.status = PaymentStatus.cancelled
        commit_or_raise(db)
        return len(payments)

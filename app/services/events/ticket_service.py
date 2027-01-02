import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session, selectinload

from app.authz import Permission, authorize
from app.cache.invalidation import CacheInvalidation
from app.db.models.events import Concert, DirectSaleCampaign, LotteryCampaign, LotteryEntry, Ticket, TicketType
from app.db.models.identity import Users
from app.db.models.marketplace import Payment
from app.exception.checkout import (
    InsufficientTicketStockError,
    LotteryEntryUnresolvedError,
    NotOnSaleError,
    PaymentAmountMismatch,
    PaymentInProgressError,
    TicketNotFoundError,
    TicketNotPayableError,
    TicketTypeNotFoundError,
    UnsupportedGatewayError,
    WrongSaleMethodError,
)
from app.exception.common import BadRequestError, ForbiddenError, NotFoundError
from app.exception.db_triggers import (
    DuplicateConcertTicketError,
    DuplicateIdempotencyKeyError,
    FanOnlyPurchaseError,
    commit_or_raise,
    flush_or_raise,
)
from app.schema.events import (
    TicketCheckoutCreate,
    TicketCreate,
    TicketSaleRead,
    TicketSalesPageRead,
    TicketUpdate,
    WonTicketCheckoutCreate,
)
from app.schema.events.direct_sale_campaign import DirectSaleCampaignStatus
from app.schema.events.lottery_entry import LotteryEntryStatus
from app.schema.events.ticket import TicketStatus
from app.schema.events.ticket_type import SaleMethod
from app.schema.identity import UserRole
from app.schema.marketplace import PaymentGateway, PaymentStatus
from app.schema.shared import AuditAction, AuditTarget, NotificationType
from app.services.events.lottery_expiry_service import LotteryExpiryService
from app.services.marketplace.payment_service import PaymentService
from app.services.shared import audit
from app.services.shared.notification_service import NotificationService
from app.utils.email_dispatch import dispatch_email
from app.utils.email_templates import EmailTemplate
from app.utils.tax import with_tax

# Fans read their own tickets and buy via checkout; create/update/delete are admin-only.
# Service-level checks mirror trg_tickets_one_per_concert.

_LIVE_STATUSES = (TicketStatus.reserved, TicketStatus.pending_payment, TicketStatus.paid, TicketStatus.used)
_UNRESOLVED_LOTTERY_STATUSES = (LotteryEntryStatus.pending, LotteryEntryStatus.won)

def _company_of(db: Session, ticket_type: TicketType) -> uuid.UUID | None:
    concert = db.get(Concert, ticket_type.concert_id)
    return concert.company_id if concert else None


class TicketService:

    @staticmethod
    def _existing_live_ticket(db: Session, user_id: uuid.UUID, concert_id: uuid.UUID) -> Ticket | None:
        return (
            db.query(Ticket)
            .join(TicketType, Ticket.ticket_type_id == TicketType.id)
            .filter(
                Ticket.user_id == user_id,
                TicketType.concert_id == concert_id,
                Ticket.status.in_(_LIVE_STATUSES),
            )
            .first()
        )

    @staticmethod
    def _unresolved_lottery_entry(db: Session, user_id: uuid.UUID, concert_id: uuid.UUID) -> LotteryEntry | None:
        # A pending or won (but unresolved) lottery entry for this concert blocks a direct-sale
        # purchase; only a lost entry or no entry allows it.
        return (
            db.query(LotteryEntry)
            .join(LotteryCampaign, LotteryEntry.campaign_id == LotteryCampaign.id)
            .join(TicketType, LotteryCampaign.ticket_type_id == TicketType.id)
            .filter(
                LotteryEntry.user_id == user_id,
                TicketType.concert_id == concert_id,
                LotteryEntry.status.in_(_UNRESOLVED_LOTTERY_STATUSES),
            )
            .first()
        )

    @staticmethod
    def _release_stale_paypal_ticket(db: Session, user_id: uuid.UUID, concert_id: uuid.UUID) -> None:
        """Cancel this fan's own unfinished PayPal checkout for a direct-sale ticket to this concert,
        so it stops counting as their one live ticket. Doesn't commit: checkout_ticket commits once
        at the end.

        Leaves everything else alone: paid tickets, mock-gateway tickets, lottery tickets (those
        have their own payment deadline), and other fans' tickets.
        """
        payment = (
            db.query(Payment)
            .filter(
                Payment.user_id == user_id,
                Payment.payment_gateway == PaymentGateway.paypal,
                Payment.status == PaymentStatus.pending,
            )
            .join(Ticket, Payment.ticket_id == Ticket.id)
            .join(TicketType, Ticket.ticket_type_id == TicketType.id)
            .filter(
                Ticket.status == TicketStatus.pending_payment,
                TicketType.sale_method == SaleMethod.direct,
                TicketType.concert_id == concert_id,
            )
            .with_for_update(of=Payment)
            .first()
        )

        if payment:
            if payment.capture_in_progress:
                raise PaymentInProgressError("Your payment for this concert is still being processed")
            PaymentService.cancel_pending_paypal_payment(db, payment)
        return None

    @staticmethod
    def _lock_and_check_direct(db: Session, user_id: uuid.UUID, data: TicketCheckoutCreate) -> tuple[Users, TicketType, int]:
        """Everything that can refuse a direct-sale purchase. Returns the fan and the ticket type,
        both locked until the transaction ends, and the price with tax. Doesn't commit."""
        user = db.query(Users).filter(Users.id == user_id).with_for_update().first()
        if not user or user.role != UserRole.fan:
            # Primary check; trg_tickets_fan_only is the backstop.
            raise FanOnlyPurchaseError("Only fan accounts can purchase tickets")

        if db.query(Payment).filter(Payment.idempotency_key == data.idempotency_key).first():
            raise DuplicateIdempotencyKeyError()

        # Release this fan's own abandoned PayPal checkout for the concert, which would otherwise
        # count as their one live ticket. Done before locking the ticket type: a PayPal capture
        # locks payment -> ticket -> ticket type, so taking the ticket type first could deadlock with
        # a capture in flight.
        concert_id = db.query(TicketType.concert_id).filter(TicketType.id == data.ticket_type_id).scalar()
        if concert_id:
            TicketService._release_stale_paypal_ticket(db, user_id, concert_id)

        ticket_type = db.query(TicketType).filter(TicketType.id == data.ticket_type_id).with_for_update().first()
        if not ticket_type:
            raise TicketTypeNotFoundError("Ticket type not found")
        if ticket_type.sale_method != SaleMethod.direct:
            raise WrongSaleMethodError("This ticket type is not sold directly — apply through the lottery instead")

        now = datetime.now(timezone.utc)
        if not ticket_type.concert.is_open_for_sales(now):
            raise NotOnSaleError("This concert is no longer on sale")
        on_sale = (
            db.query(DirectSaleCampaign)
            .filter(
                DirectSaleCampaign.ticket_type_id == ticket_type.id,
                DirectSaleCampaign.status == DirectSaleCampaignStatus.open,
                DirectSaleCampaign.sale_start_at <= now,
                DirectSaleCampaign.sale_end_at >= now,
            )
            .first()
        )
        if not on_sale:
            raise NotOnSaleError("This ticket type is not currently on sale")

        if ticket_type.sold_quantity >= ticket_type.total_quantity:
            raise InsufficientTicketStockError("No tickets left for this tier")

        if TicketService._existing_live_ticket(db, user_id, ticket_type.concert_id):
            # Primary check; trg_tickets_one_per_concert is the backstop.
            raise DuplicateConcertTicketError("You already hold a live ticket for this concert")

        if TicketService._unresolved_lottery_entry(db, user_id, ticket_type.concert_id):
            raise LotteryEntryUnresolvedError(
                "You have a pending or won lottery application for this concert — resolve it before buying a direct-sale ticket"
            )

        total_amount = with_tax(ticket_type.price)
        if data.amount != total_amount:
            raise PaymentAmountMismatch("Payment amount does not match ticket price!")

        return user, ticket_type, total_amount

    # Direct-sale purchase. Holds a row lock on the ticket type until the single commit at the end,
    # so two fans can't both buy the last seat.
    @staticmethod
    def checkout_ticket(db: Session, user_id: uuid.UUID, data: TicketCheckoutCreate) -> Ticket:
        paypal_order = None
        if data.gateway == PaymentGateway.paypal:
            TicketService._lock_and_check_direct(db, user_id, data)  # dry run: refuse before asking PayPal
            paypal_order = PaymentService.open_paypal_order(db, data)
        user, ticket_type, total_amount = TicketService._lock_and_check_direct(db, user_id, data)

        ticket = Ticket(ticket_type_id=ticket_type.id, user_id=user_id, status=TicketStatus.pending_payment)
        db.add(ticket)
        flush_or_raise(db)  # populates ticket.id for create_ticket_payment

        payment = PaymentService.create_ticket_payment(db, user_id, ticket, data, paypal_order)
        if not payment:
            raise UnsupportedGatewayError("Unsupported payment gateway!")
        confirmed = payment.status == PaymentStatus.success and ticket.status == TicketStatus.paid
        if confirmed:
            ticket_type.sold_quantity += 1
            NotificationService.create_notification(db, user_id, NotificationType.ticket_confirmation, ticket_id=ticket.id)
        commit_or_raise(db)
        # sold_quantity is part of the cached concert detail.
        CacheInvalidation.delete_cached_concert_detail(ticket_type.concert_id)
        # Only after the commit succeeded, so a failed commit never sends a confirmation.
        if confirmed:
            email_body = EmailTemplate.TICKET_CONFIRMED.render(
                email=user.email, ticket_id=ticket.id, tier=ticket_type.tier, price=total_amount
            )
            dispatch_email(user.email, EmailTemplate.TICKET_CONFIRMED.subject, email_body)
        db.refresh(ticket)
        return ticket

    @staticmethod
    def _lock_and_check_win(db: Session, user_id: uuid.UUID, ticket_id: uuid.UUID, data: WonTicketCheckoutCreate) -> tuple[Ticket, TicketType, int]:
        """Everything that can refuse paying for a lottery win. Returns the ticket and its type, both
        locked until the transaction ends, and the price with tax. Commits only to expire a win
        whose deadline has passed."""
        if db.query(Payment).filter(Payment.idempotency_key == data.idempotency_key).first():
            raise DuplicateIdempotencyKeyError()

        ticket = db.query(Ticket).filter(Ticket.id == ticket_id).with_for_update().first()
        if not ticket or ticket.user_id != user_id:
            raise TicketNotFoundError("Ticket not found")

        ticket_type = db.query(TicketType).filter(TicketType.id == ticket.ticket_type_id).with_for_update().first()
        if not ticket_type:
            raise TicketNotPayableError("This ticket isn't a payable lottery win")

        if ticket_type.sale_method == SaleMethod.direct or ticket.status != TicketStatus.pending_payment:
            raise TicketNotPayableError("This ticket isn't a payable lottery win")

        # Claiming a capture takes this ticket's lock too, so none can start from here on.
        earlier = db.query(Payment).filter(Payment.ticket_id == ticket.id, Payment.status == PaymentStatus.pending).all()
        if any(payment.capture_in_progress for payment in earlier):
            raise PaymentInProgressError("Your payment for this ticket is still being processed")

        if LotteryExpiryService.is_past_deadline(ticket):
            # Past the deadline: expire the ticket and release its seat. A pending PayPal payment
            # from an earlier attempt is ended by the scheduled sweep.
            LotteryExpiryService.expire_win(ticket, ticket_type)
            commit_or_raise(db)
            CacheInvalidation.delete_cached_concert_detail(ticket_type.concert_id)
            raise TicketNotPayableError("The payment deadline for this ticket has passed", code="payment_deadline_passed")

        # The unpaid win itself is left to the deadline sweep.
        if not ticket_type.concert.is_open_for_sales():
            raise TicketNotPayableError("This concert is over or has been cancelled", code="concert_closed")

        total_amount = with_tax(ticket_type.price)
        if data.amount != total_amount:
            raise PaymentAmountMismatch("Payment amount does not match ticket price!")

        return ticket, ticket_type, total_amount

    # Pays for a ticket created by the lottery draw. The draw already counted the seat in
    # sold_quantity, so this doesn't change it.
    @staticmethod
    def checkout_won_ticket(db: Session, user_id: uuid.UUID, ticket_id: uuid.UUID, data: WonTicketCheckoutCreate) -> Ticket:
        paypal_order = None
        if data.gateway == PaymentGateway.paypal:
            TicketService._lock_and_check_win(db, user_id, ticket_id, data)  # dry run: refuse before asking PayPal
            paypal_order = PaymentService.open_paypal_order(db, data)
        ticket, ticket_type, total_amount = TicketService._lock_and_check_win(db, user_id, ticket_id, data)

        payment = PaymentService.create_ticket_payment(db, user_id, ticket, data, paypal_order)
        if not payment:
            raise UnsupportedGatewayError("Unsupported payment gateway!")
        confirmed = payment.status == PaymentStatus.success
        if confirmed:
            NotificationService.create_notification(db, user_id, NotificationType.lottery_payment_confirmation, ticket_id=ticket.id)

        commit_or_raise(db)
        # Only after the commit succeeded, so a failed commit never sends a confirmation.
        user = db.get(Users, user_id) if confirmed else None
        if user:
            email_body = EmailTemplate.LOTTERY_PAYMENT_CONFIRMED.render(
                email=user.email, ticket_id=ticket.id, tier=ticket_type.tier, price=total_amount
            )
            dispatch_email(user.email, EmailTemplate.LOTTERY_PAYMENT_CONFIRMED.subject, email_body)
        db.refresh(ticket)
        return ticket

    @staticmethod
    def add_ticket(db: Session, data: TicketCreate, actor: Users) -> Ticket:
        ticket_type = db.get(TicketType, data.ticket_type_id)
        if not ticket_type:
            raise NotFoundError("Ticket type not found")
        target_user = db.get(Users, data.user_id)
        if not target_user:
            raise NotFoundError("User not found")
        if target_user.role != UserRole.fan:
            # Checks the ticket's recipient (data.user_id), not the admin caller.
            raise ForbiddenError("Tickets can only be issued to fan accounts")
        if data.lottery_entry_id is not None and not db.get(LotteryEntry, data.lottery_entry_id):
            raise NotFoundError("Lottery entry not found")

        if TicketService._existing_live_ticket(db, data.user_id, ticket_type.concert_id):
            raise BadRequestError("This user already holds a live ticket for this concert")

        db_ticket = Ticket(
            id=uuid.uuid4(),  # set now: the audit event refers to it before the flush
            ticket_type_id=data.ticket_type_id, user_id=data.user_id, lottery_entry_id=data.lottery_entry_id,
        )
        db.add(db_ticket)
        audit.record(db, actor, AuditAction.ticket_created, AuditTarget.ticket, db_ticket.id,
                     company_id=_company_of(db, ticket_type),
                     changes=audit.diff({}, {"ticket_type_id": data.ticket_type_id, "user_id": data.user_id,
                                             "lottery_entry_id": data.lottery_entry_id}))
        commit_or_raise(db)
        db.refresh(db_ticket)
        return db_ticket

    @staticmethod
    def get_my_tickets(db: Session, current_user: Users) -> list[Ticket]:
        return (
            db.query(Ticket)
            .filter(Ticket.user_id == current_user.id)
            .options(selectinload(Ticket.ticket_type))
            .all()
        )

    @staticmethod
    def get_ticket(db: Session, id: uuid.UUID) -> Ticket | None:
        return (
            db.query(Ticket)
            .filter(Ticket.id == id)
            .options(selectinload(Ticket.ticket_type))
            .first()
        )

    @staticmethod
    def get_ticket_for_user(db: Session, id: uuid.UUID, current_user: Users) -> Ticket:
        """A ticket for its holder or an admin. Managers get no special access: their company's
        tickets are on the sales page."""
        ticket = TicketService.get_ticket(db, id)
        if not ticket:
            raise NotFoundError("Ticket not found")
        if current_user.role != UserRole.admin and ticket.user_id != current_user.id:
            raise ForbiddenError("You can only view your own tickets")
        return ticket

    # Paginated ticket sales for one concert; managers are limited to their own company.
    @staticmethod
    def get_concert_ticket_sales(db: Session, concert_id: uuid.UUID, current_user: Users, page: int = 1, limit: int = 10) -> TicketSalesPageRead:
        concert = db.get(Concert, concert_id)
        if not concert:
            raise NotFoundError("Concert not found")
        authorize(current_user, Permission.console_read, concert.company_id, "Managers can only view ticket sales for their own company's concerts")

        query = (
            db.query(Ticket)
            .join(TicketType, Ticket.ticket_type_id == TicketType.id)
            .filter(TicketType.concert_id == concert_id)
            .options(selectinload(Ticket.ticket_type))
            .order_by(Ticket.created_at.desc())
        )
        total = query.order_by(None).count()
        offset = (page - 1) * limit
        rows = query.offset(offset).limit(limit).all()

        data = [
            TicketSaleRead(
                ticket_id=ticket.id,
                tier=ticket.ticket_type.tier,
                status=ticket.status,
                price=ticket.ticket_type.price,
                source=SaleMethod.lottery if ticket.ticket_type.sale_method == SaleMethod.lottery else SaleMethod.direct,
                created_at=ticket.created_at,
            )
            for ticket in rows
        ]
        return TicketSalesPageRead(page=page, limit=limit, count=total, data=data)

    @staticmethod
    def update_ticket(db: Session, id: uuid.UUID, data: TicketUpdate, actor: Users) -> Ticket:
        db_ticket = db.get(Ticket, id)
        if not db_ticket:
            raise NotFoundError("Ticket not found")
        given = data.model_dump(exclude_none=True)
        changes = audit.diff({field: getattr(db_ticket, field) for field in given}, given)
        if changes:
            audit.record(db, actor, AuditAction.ticket_updated, AuditTarget.ticket, id,
                         company_id=_company_of(db, db_ticket.ticket_type), changes=changes)
        if data.status is not None:
            db_ticket.status = data.status
        if data.issued_code is not None:
            db_ticket.issued_code = data.issued_code
        if data.payment_id is not None:
            db_ticket.payment_id = data.payment_id
        if data.payment_deadline_at is not None:
            db_ticket.payment_deadline_at = data.payment_deadline_at
        db.commit()
        db.refresh(db_ticket)
        return db_ticket

    @staticmethod
    def delete_ticket(db: Session, id: uuid.UUID, actor: Users) -> Ticket:
        db_ticket = db.get(Ticket, id)
        if not db_ticket:
            raise NotFoundError("Ticket not found")
        audit.record(db, actor, AuditAction.ticket_deleted, AuditTarget.ticket, id,
                     company_id=_company_of(db, db_ticket.ticket_type),
                     changes=audit.diff({"ticket_type_id": db_ticket.ticket_type_id, "user_id": db_ticket.user_id,
                                         "status": db_ticket.status}, {}))
        db.delete(db_ticket)
        db.commit()
        return db_ticket

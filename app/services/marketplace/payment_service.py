import logging
import uuid
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from app.db.models.events import Ticket, TicketType
from app.db.models.marketplace import Order, Payment
from app.db.models.marketplace import ShippingStatus as ModelShipStatus
from app.exception.checkout import PaymentGatewayError, PaymentInProgressError
from app.exception.db_triggers import commit_or_raise
from app.schema.events import TicketCheckoutCreate, WonTicketCheckoutCreate
from app.schema.events.ticket import TicketStatus
from app.schema.events.ticket_type import SaleMethod
from app.schema.marketplace import OrderStatus, PaymentCreate, PaymentGateway, PaymentStatus
from app.schema.marketplace import ShippingStatus as SchemaShipStatus
from app.services.analytics.domain_events import DomainEvents
from app.utils.mock_id import generate_mock_id
from app.utils.paypal_client import create_order, extract_approval_url

logger = logging.getLogger(__name__)


class PaymentService:

    @staticmethod
    def open_paypal_order(db: Session, data: PaymentCreate | TicketCheckoutCreate | WonTicketCheckoutCreate) -> dict:
        """Create the PayPal order for a checkout. Ends the current transaction first, discarding what
        it did, so PayPal is asked with no row lock and no pooled connection held."""
        db.rollback()
        # The amount is part of the id: a retry after the price or cart changed needs a new order.
        return PaymentService._create_paypal_order(data.amount, f"{data.idempotency_key}-{data.amount}")

    @staticmethod
    def _create_paypal_order(amount: int, request_id: str | None = None) -> dict:
        """create_order, with PayPal's HTTP and network failures turned into PaymentGatewayError."""
        try:
            return create_order(str(amount), "JPY", request_id=request_id)
        except httpx.HTTPError as e:
            logger.warning("PayPal create_order failed: %s", e)
            raise PaymentGatewayError("PayPal create_order failed") from e

    @staticmethod
    def create_payment(db:Session, user_id:uuid.UUID, order:Order, data:PaymentCreate, paypal_order: dict | None = None) -> Payment:
        # Doesn't commit; the caller does. `paypal_order` comes from open_paypal_order.
        gateway = PaymentGateway(data.gateway)
        pg_approval_url = None
        if gateway == PaymentGateway.mock:
            is_success = data.simulate_succ
            if not is_success:
                payment_status = PaymentStatus.failed
                pg_order_id = pg_payment_id = pg_signature = None
                order.status = OrderStatus.cancelled
                shipstatus = ModelShipStatus(order_id=order.id, status=SchemaShipStatus.cancelled)
            else:
                payment_status = PaymentStatus.success
                ids = generate_mock_id()
                pg_order_id = ids["order_id"]
                pg_payment_id = ids["payment_id"]
                pg_signature = ids["signature_id"]
                order.status = OrderStatus.confirmed
                shipstatus = ModelShipStatus(order_id=order.id, status=SchemaShipStatus.pending)
                DomainEvents.order_confirmed(db, order, data.amount)
        elif gateway == PaymentGateway.paypal:
            payment_status = PaymentStatus.pending
            # YOUR CODE 6d: once 6a-6c are done, use paypal_order alone; this fallback asks under locks.
            order_response = paypal_order or PaymentService._create_paypal_order(data.amount)
            pg_order_id = order_response["id"]
            pg_approval_url = extract_approval_url(order_response)
            pg_payment_id = pg_signature = None
            order.status = OrderStatus.pending
            shipstatus = ModelShipStatus(order_id=order.id, status=SchemaShipStatus.pending)

        db.add(shipstatus)
        payment = Payment(
            order_id=order.id,
            user_id=user_id,
            amount=data.amount,
            status=payment_status,
            payment_gateway=gateway,
            is_paid=(payment_status == PaymentStatus.success),
            pg_order_id=pg_order_id,
            pg_payment_id=pg_payment_id,
            pg_signature=pg_signature,
            pg_approval_url=pg_approval_url,
            idempotency_key=data.idempotency_key,
        )
        db.add(payment)
        db.flush()
        return payment

    @staticmethod
    def create_ticket_payment(db:Session, user_id:uuid.UUID, ticket:Ticket, data:TicketCheckoutCreate | WonTicketCheckoutCreate,
                              paypal_order: dict | None = None) -> Payment:
        # Doesn't commit: the caller holds a lock on the ticket type and commits once at the end.
        # Requires ticket.id to be populated (the caller flushes first).
        gateway = PaymentGateway(data.gateway)
        payment_status = PaymentStatus.pending
        pg_approval_url = None
        if gateway == PaymentGateway.mock:
            is_success = data.simulate_succ
            if not is_success:
                if ticket.ticket_type.sale_method == SaleMethod.direct:
                    ticket.status = TicketStatus.cancelled
                payment_status = PaymentStatus.failed
                pg_order_id = pg_payment_id = pg_signature = None

            else:
                payment_status = PaymentStatus.success
                ids = generate_mock_id()
                pg_order_id = ids["order_id"]
                pg_payment_id = ids["payment_id"]
                pg_signature = ids["signature_id"]
                ticket.status = TicketStatus.paid
                DomainEvents.ticket_paid(db, ticket, ticket.ticket_type, data.amount)
        elif gateway == PaymentGateway.paypal:
            # YOUR CODE 6d: once 6a-6c are done, use paypal_order alone; this fallback asks under locks.
            order_response = paypal_order or PaymentService._create_paypal_order(data.amount)
            pg_order_id = order_response["id"]
            pg_approval_url = extract_approval_url(order_response)
            pg_payment_id = pg_signature = None

        payment = Payment(
            order_id=None,
            ticket_id=ticket.id,
            user_id=user_id,
            amount=data.amount,
            status=payment_status,
            payment_gateway=gateway,
            is_paid=(payment_status == PaymentStatus.success),
            pg_order_id=pg_order_id,
            pg_payment_id=pg_payment_id,
            pg_signature=pg_signature,
            pg_approval_url=pg_approval_url,
            idempotency_key=data.idempotency_key,
        )
        db.add(payment)
        db.flush()  # populates payment.id
        ticket.payment_id = payment.id
        return payment

    @staticmethod
    def fetch_payment_status(db:Session, user_id:uuid.UUID, order_id:uuid.UUID) -> Payment | None:
        return db.query(Payment).filter(Payment.user_id==user_id, Payment.order_id==order_id).first()

    @staticmethod
    def fetch_ticket_payment_status(db:Session, user_id:uuid.UUID, ticket_id:uuid.UUID) -> Payment | None:
        return db.query(Payment).filter(Payment.user_id==user_id, Payment.ticket_id==ticket_id).first()

    @staticmethod
    def fetch_all_payments(db:Session, user_id:uuid.UUID) -> list[Payment]:
        return db.query(Payment).filter(Payment.user_id==user_id).all()

    # --- Abandoned PayPal checkouts: a fan who closes PayPal's page leaves a pending payment that
    # nothing would ever finish. It's cancelled when the fan clicks "Cancel" on PayPal
    # (cancel_paypal_payment) or when they check out again (TicketService/OrderService release
    # helpers). Until its capture is claimed a pending checkout holds no stock or seat, so cancelling
    # only changes statuses; once claimed, it can't be cancelled (PaypalCaptureService).

    @staticmethod
    def cancel_pending_paypal_payment(
        db: Session, payment: Payment, final_status: PaymentStatus = PaymentStatus.cancelled
    ) -> None:
        """End a PayPal payment that is still pending, together with what it was paying for: a
        direct-sale ticket, or an order and its shipping status. The payment ends as `cancelled`
        (the fan backed out) or, with `final_status=failed`, as failed (it can no longer be
        captured). The caller has already locked `payment` and checked that no capture of it is in
        progress, or has given back what that capture reserved. Doesn't commit.

        A cancelled payment can't be captured later: only a pending one is ever claimed.
        """
        if payment.status != PaymentStatus.pending or payment.payment_gateway != PaymentGateway.paypal:
            return None

        if payment.ticket_id:
            ticket = (
                db.query(Ticket)
                .join(TicketType, Ticket.ticket_type_id == TicketType.id)
                .filter(
                    Ticket.id == payment.ticket_id,
                    Ticket.status == TicketStatus.pending_payment,
                    TicketType.sale_method == SaleMethod.direct,
                )
                .with_for_update(of=Ticket)
                .first()
            )
            # A lottery win isn't matched: it keeps its seat until its own payment deadline, and the
            # fan can start a new payment for it.
            if ticket:
                ticket.status = TicketStatus.cancelled
        elif payment.order_id:
            order = db.query(Order).filter(Order.id == payment.order_id).with_for_update().first()
            if order and order.status == OrderStatus.pending:
                order.status = OrderStatus.cancelled
                shipstatus = (
                    db.query(ModelShipStatus)
                    .filter(ModelShipStatus.order_id == order.id)
                    .with_for_update()
                    .first()
                )
                if shipstatus:
                    shipstatus.status = SchemaShipStatus.cancelled
                    shipstatus.updated_at = datetime.now(timezone.utc)
        payment.status = final_status
        db.flush()  # caller commits
        return None

    @staticmethod
    def fail_uncapturable_payment(db: Session, payment: Payment) -> Payment:
        """The fan approved on PayPal, but what they were paying for can't be had any more (sold
        out, the product was taken off sale, or the concert is over or cancelled). Nothing was captured, so no money moved: fail the
        payment, release the ticket or order, and commit. The payment comes back with status
        `failed`, so the capture endpoint answers like it does for a declined capture, instead of
        a 404 that leaves the ticket or order pending.
        """
        PaymentService.cancel_pending_paypal_payment(db, payment, PaymentStatus.failed)
        commit_or_raise(db)
        return payment

    @staticmethod
    def cancel_paypal_payment(db: Session, pg_order_id: str, user_id: uuid.UUID) -> Payment | None:
        """The fan backed out on PayPal's approval page: cancel their pending payment for
        `pg_order_id` and what it was paying for, then commit. None when there's no such payment,
        it isn't theirs, or it's no longer pending (already captured or cancelled); the router
        answers 404 for all three, like capture does.
        """
        payment = (
            db.query(Payment)
            .filter(
                Payment.pg_order_id == pg_order_id,
                Payment.user_id == user_id,
                Payment.status == PaymentStatus.pending,
                Payment.payment_gateway == PaymentGateway.paypal,
            )
            .with_for_update()
            .first()
        )
        if not payment:
            return None
        if payment.capture_in_progress:
            raise PaymentInProgressError("PayPal is already processing this payment")
        PaymentService.cancel_pending_paypal_payment(db, payment)
        commit_or_raise(db)
        return payment

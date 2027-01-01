import logging
import uuid
from datetime import datetime, timezone

import httpx
from sqlalchemy.orm import Session

from app.cache.invalidation import CacheInvalidation
from app.db.models.events import Ticket, TicketType
from app.db.models.marketplace import Cart, Order, OrderItem, Payment, Product
from app.db.models.marketplace import ShippingStatus as ModelShipStatus
from app.exception.checkout import PaymentGatewayError
from app.exception.db_triggers import commit_or_raise
from app.schema.events import TicketCheckoutCreate, WonTicketCheckoutCreate
from app.schema.events.ticket import TicketStatus
from app.schema.events.ticket_type import SaleMethod
from app.schema.marketplace import OrderStatus, PaymentCreate, PaymentGateway, PaymentStatus
from app.schema.marketplace import ShippingStatus as SchemaShipStatus
from app.schema.shared import NotificationType
from app.services.analytics.domain_events import DomainEvents
from app.services.events.lottery_expiry_service import LotteryExpiryService
from app.services.shared.notification_service import NotificationService
from app.utils.mock_id import generate_mock_id
from app.utils.paypal_client import (
    capture_id_from_response,
    capture_order,
    capture_status_from_response,
    create_order,
    extract_approval_url,
)

logger = logging.getLogger(__name__)


class PaymentService:

    @staticmethod
    def _create_paypal_order(amount: float) -> dict:
        """create_order, with PayPal's HTTP and network failures turned into PaymentGatewayError."""
        try:
            return create_order(str(amount), "JPY")
        except httpx.HTTPError as e:
            logger.warning("PayPal create_order failed: %s", e)
            raise PaymentGatewayError("PayPal create_order failed") from e

    @staticmethod
    def create_payment(db:Session, user_id:uuid.UUID, order:Order, data:PaymentCreate) -> Payment:
        # Doesn't commit; the caller does.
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
            order_response = PaymentService._create_paypal_order(data.amount)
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
    def create_ticket_payment(db:Session, user_id:uuid.UUID, ticket:Ticket, data:TicketCheckoutCreate | WonTicketCheckoutCreate) -> Payment:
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
            order_response = PaymentService._create_paypal_order(data.amount)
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
    # helpers). A pending checkout holds no stock or seat, so cancelling only changes statuses.

    @staticmethod
    def cancel_pending_paypal_payment(
        db: Session, payment: Payment, final_status: PaymentStatus = PaymentStatus.cancelled
    ) -> None:
        """End a PayPal payment that is still pending, together with what it was paying for: a
        direct-sale ticket, or an order and its shipping status. The payment ends as `cancelled`
        (the fan backed out) or, with `final_status=failed`, as failed (it can no longer be
        captured). The caller has already locked `payment` and checked that it's a pending PayPal
        payment. Doesn't commit.

        Nothing else needs undoing: stock and sold_quantity only change when a payment is captured,
        and a cancelled payment can't be captured later, because finalize_paypal_payment only
        captures a pending one.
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
    def _fail_uncapturable_payment(db: Session, payment: Payment) -> Payment:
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
        PaymentService.cancel_pending_paypal_payment(db, payment)
        commit_or_raise(db)
        return payment

    @staticmethod
    def _capture_outcome(capture_response: dict) -> str:
        """'completed', 'pending' or 'failed', from the capture's own status.

        The order's top-level COMPLETED only says the capture call went through; the money moved
        only if the capture itself is COMPLETED. A PENDING capture (held for review) may still
        complete or be denied later, so it is neither paid nor failed. A COMPLETED order whose
        response lists no capture can't be confirmed either, so it is treated as pending too.
        """
        capture_status = capture_status_from_response(capture_response)
        if capture_status == "COMPLETED":
            return "completed"
        if capture_status == "PENDING":
            return "pending"
        if capture_status is None and capture_response.get("status") == "COMPLETED":
            return "pending"
        return "failed"

    @staticmethod
    def _hold_pending_capture(db: Session, payment: Payment, capture_response: dict) -> Payment:
        """Leave the payment, and its ticket or order, pending: PayPal has not settled the
        capture. The capture id is kept so the payment can be reconciled later (bugs.md #8)."""
        payment.pg_payment_id = capture_id_from_response(capture_response)
        logger.warning("PayPal order %s: capture not completed yet (%s); payment %s stays pending",
                       payment.pg_order_id, capture_status_from_response(capture_response), payment.id)
        commit_or_raise(db)
        return payment

    @staticmethod
    def finalize_paypal_payment(db:Session, pg_order_id:str, user_id: uuid.UUID | None = None) -> Payment | None:
        payment = db.query(Payment).filter(Payment.pg_order_id==pg_order_id).with_for_update().first()
        if not payment or payment.status != PaymentStatus.pending or (user_id and payment.user_id!= user_id):
            return None
        if payment.ticket_id:
            ticket = db.query(Ticket).filter(Ticket.id==payment.ticket_id).with_for_update().first()
            if not ticket or ticket.status != TicketStatus.pending_payment or (user_id and ticket.user_id != user_id):
                return None
            ticket_type = db.query(TicketType).filter(TicketType.id == ticket.ticket_type_id).with_for_update().first()
            if not ticket_type:
                return None
            if ticket_type.sale_method == SaleMethod.direct and ticket_type.total_quantity - ticket_type.sold_quantity <= 0:
                return PaymentService._fail_uncapturable_payment(db, payment)
            elif ticket_type.sale_method == SaleMethod.lottery:
                if LotteryExpiryService.is_past_deadline(ticket):
                    # Past the deadline: expire the ticket and release its seat, and end this
                    # payment too (nothing is captured, so no money moved).
                    LotteryExpiryService.expire_win(ticket, ticket_type)
                    payment.status = PaymentStatus.cancelled
                    commit_or_raise(db)
                    CacheInvalidation.delete_cached_concert_detail(ticket_type.concert_id)
                    return None
            if not ticket_type.concert.is_open_for_sales():
                return PaymentService._fail_uncapturable_payment(db, payment)

            paypal_payment = capture_order(pg_order_id)
            outcome = PaymentService._capture_outcome(paypal_payment)
            if outcome == "pending":
                return PaymentService._hold_pending_capture(db, payment, paypal_payment)
            if outcome == "completed":
                payment.status = PaymentStatus.success
                payment.is_paid = True
                payment.pg_payment_id = capture_id_from_response(paypal_payment)
                ticket.status = TicketStatus.paid
                ticket.payment_id = payment.id
                DomainEvents.ticket_paid(db, ticket, ticket_type, payment.amount)
                if ticket_type.sale_method == SaleMethod.direct:
                    ticket_type.sold_quantity += 1
                    NotificationService.create_notification(db, ticket.user_id, NotificationType.ticket_confirmation, ticket_id=ticket.id)
                elif ticket_type.sale_method == SaleMethod.lottery:
                    NotificationService.create_notification(db, ticket.user_id, NotificationType.lottery_payment_confirmation, ticket_id=ticket.id)
            else:
                payment.status = PaymentStatus.failed
                if ticket_type.sale_method == SaleMethod.direct:
                    ticket.status = TicketStatus.cancelled
        elif payment.order_id:
            order = db.query(Order).filter(Order.id == payment.order_id).with_for_update().first()
            if not order or (user_id and order.user_id != user_id) or (order.status != OrderStatus.pending):
                return None
            order_items = db.query(OrderItem).filter(OrderItem.order_id == payment.order_id).all()
            product_ids = [order_item.product_id for order_item in order_items]
            products = db.query(Product).filter(Product.id.in_(product_ids)).with_for_update().all()
            if len(order_items) == 0 or len(products) == 0:
                return None
            # A product taken off sale after the fan ordered it, or short on stock by now, can't be
            # captured: fail the payment and release the order instead of leaving it pending.
            if any(not product.is_active for product in products):
                return PaymentService._fail_uncapturable_payment(db, payment)
            for product in products:
                item = next((order_item for order_item in order_items if order_item.product_id == product.id), None)
                if product.quantity < item.quantity:
                    return PaymentService._fail_uncapturable_payment(db, payment)
            paypal_payment = capture_order(pg_order_id)
            outcome = PaymentService._capture_outcome(paypal_payment)
            if outcome == "pending":
                return PaymentService._hold_pending_capture(db, payment, paypal_payment)
            if outcome == "completed":
                payment.status = PaymentStatus.success
                payment.is_paid = True
                payment.pg_payment_id = capture_id_from_response(paypal_payment)

                for product in products:
                    item = next((order_item for order_item in order_items if order_item.product_id == product.id), None)
                    product.quantity-=item.quantity

                db.query(Cart).filter(Cart.user_id==payment.user_id, Cart.product_id.in_(product_ids)).delete()
                new_ship_status = SchemaShipStatus.pending
                order.status = OrderStatus.confirmed
                DomainEvents.order_confirmed(db, order, payment.amount)
                NotificationService.create_notification(db, payment.user_id, NotificationType.order_confirmation, order_id=order.id)
            else:
                payment.status = PaymentStatus.failed
                order.status = OrderStatus.cancelled
                new_ship_status = SchemaShipStatus.cancelled
            # Update the order's existing shipping_status row (one per order).
            shipstatus = db.query(ModelShipStatus).filter(ModelShipStatus.order_id == order.id).first()
            if shipstatus is None:
                shipstatus = ModelShipStatus(order_id=order.id)
                db.add(shipstatus)
            shipstatus.status = new_ship_status
            shipstatus.updated_at = datetime.now(timezone.utc)

        commit_or_raise(db)
        if payment.status == PaymentStatus.success:
            if payment.ticket_id:
                # sold_quantity is part of the cached concert detail.
                CacheInvalidation.delete_cached_concert_detail(ticket_type.concert_id)
            else:
                # Stock changed: clear both the list pages and the product detail pages.
                CacheInvalidation.delete_cached_products()
                CacheInvalidation.delete_cached_product_details()
        return payment

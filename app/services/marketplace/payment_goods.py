import uuid
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.cache.invalidation import CacheInvalidation
from app.db.models.events import Ticket, TicketType
from app.db.models.marketplace import Cart, Order, OrderItem, Payment, Product, ShippingStatus
from app.schema.events.ticket import TicketStatus
from app.schema.events.ticket_type import SaleMethod
from app.schema.marketplace import OrderStatus
from app.schema.marketplace import ShippingStatus as SchemaShippingStatus
from app.schema.shared import NotificationType
from app.services.analytics.domain_events import DomainEvents
from app.services.events.lottery_expiry_service import LotteryExpiryService
from app.services.shared.notification_service import NotificationService


class PaymentGoods:
    """What a PayPal payment is for: one ticket, or an order's products. Its rows are locked from
    lock() until the caller commits or rolls back. Nothing here commits.

    A lottery win's seat was counted by the draw, so reserve() and release() leave it alone.
    """

    def __init__(self, ticket: Ticket | None = None, ticket_type: TicketType | None = None,
                 order: Order | None = None, units: list[tuple[Product, int]] | None = None) -> None:
        self.ticket = ticket
        self.ticket_type = ticket_type
        self.order = order
        self.units = units or []
        # Read now: after a commit, reading it off the row would open a new transaction.
        self._concert_id: uuid.UUID | None = ticket_type.concert_id if ticket_type else None

    @staticmethod
    def lock(db: Session, payment: Payment) -> "PaymentGoods | None":
        """Lock in the order every payment path uses: (payment) -> ticket -> ticket type, or
        (payment) -> order -> products by id. None if what was being paid for no longer exists."""
        if payment.ticket_id:
            ticket = db.query(Ticket).filter(Ticket.id == payment.ticket_id).with_for_update().populate_existing().first()
            if not ticket:
                return None
            ticket_type = (
                db.query(TicketType).filter(TicketType.id == ticket.ticket_type_id)
                .with_for_update().populate_existing().one()
            )
            return PaymentGoods(ticket=ticket, ticket_type=ticket_type)

        order = db.query(Order).filter(Order.id == payment.order_id).with_for_update().populate_existing().first()
        if not order:
            return None
        quantities = {
            item.product_id: item.quantity
            for item in db.query(OrderItem).filter(OrderItem.order_id == order.id).all()
        }
        products = (
            db.query(Product).filter(Product.id.in_(quantities)).order_by(Product.id)
            .with_for_update().populate_existing().all()
        )
        if not products:
            return None
        return PaymentGoods(order=order, units=[(product, quantities[product.id]) for product in products])

    @property
    def is_unpaid(self) -> bool:
        """Still waiting for this payment: not paid, cancelled or expired."""
        if self.ticket:
            return self.ticket.status == TicketStatus.pending_payment
        return self.order.status == OrderStatus.pending

    @property
    def is_overdue_win(self) -> bool:
        """A lottery win whose payment deadline has passed."""
        return bool(self.ticket) and self.ticket_type.sale_method == SaleMethod.lottery \
            and LotteryExpiryService.is_past_deadline(self.ticket)

    @property
    def is_available(self) -> bool:
        """It can still be sold: seats or stock left, the product on sale, the concert not over."""
        if self.ticket:
            has_seat = self.ticket_type.sale_method == SaleMethod.lottery \
                or self.ticket_type.sold_quantity < self.ticket_type.total_quantity
            return has_seat and self.ticket_type.concert.is_open_for_sales()
        return all(product.is_active and product.quantity >= quantity for product, quantity in self.units)

    def reserve(self) -> None:
        """Take the seat or stock now, before the money."""
        self._move(1)

    def release(self) -> None:
        """Give back what reserve() took."""
        self._move(-1)

    def _move(self, direction: int) -> None:
        if self.ticket and self.ticket_type.sale_method == SaleMethod.direct:
            self.ticket_type.sold_quantity += direction
        for product, quantity in self.units:
            product.quantity -= direction * quantity

    def deliver(self, db: Session, payment: Payment) -> None:
        """Everything a successful payment means for the fan. Doesn't touch stock or the payment."""
        if self.ticket:
            self.ticket.status = TicketStatus.paid
            self.ticket.payment_id = payment.id
            DomainEvents.ticket_paid(db, self.ticket, self.ticket_type, payment.amount)
            kind = NotificationType.ticket_confirmation if self.ticket_type.sale_method == SaleMethod.direct \
                else NotificationType.lottery_payment_confirmation
            NotificationService.create_notification(db, self.ticket.user_id, kind, ticket_id=self.ticket.id)
            return
        self.order.status = OrderStatus.confirmed
        self.remove_from_cart(db)
        # One shipping_status row per order, made at checkout.
        shipping = db.query(ShippingStatus).filter(ShippingStatus.order_id == self.order.id).first()
        if shipping is None:
            shipping = ShippingStatus(order_id=self.order.id)
            db.add(shipping)
        shipping.status = SchemaShippingStatus.pending
        shipping.updated_at = datetime.now(timezone.utc)
        DomainEvents.order_confirmed(db, self.order, payment.amount)
        NotificationService.create_notification(db, self.order.user_id, NotificationType.order_confirmation, order_id=self.order.id)

    def remove_from_cart(self, db: Session) -> None:
        """Take an order's products out of the fan's cart. Nothing to do for a ticket."""
        if self.order:
            product_ids = [product.id for product, _ in self.units]
            db.query(Cart).filter(Cart.user_id == self.order.user_id, Cart.product_id.in_(product_ids)).delete()

    def clear_caches(self) -> None:
        """Cached pages show seats and stock. Call after the commit; it doesn't touch the database."""
        if self._concert_id:
            CacheInvalidation.delete_cached_concert_detail(self._concert_id)
        else:
            CacheInvalidation.delete_cached_products()
            CacheInvalidation.delete_cached_product_details()

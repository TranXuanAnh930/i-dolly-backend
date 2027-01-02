import uuid
from datetime import datetime, timezone

from sqlalchemy import case, func, or_, select, union_all
from sqlalchemy.orm import Query, Session, selectinload

from app.authz import Permission, as_principal, is_allowed
from app.cache.invalidation import CacheInvalidation
from app.db.models.identity import Users
from app.db.models.marketplace import (
    AlbumDetail,
    Cart,
    MerchDetail,
    Order,
    OrderItem,
    Payment,
    Product,
    ShippingAddress,
    ShippingStatus,
)
from app.db.models.talent import Group, Idol
from app.exception.checkout import (
    AddressIdError,
    CartItemError,
    InsufficientStockError,
    PaymentAmountMismatch,
    PaymentInProgressError,
    ProductUnavailableError,
    UnsupportedGatewayError,
)
from app.exception.common import BadRequestError, ForbiddenError, NotFoundError
from app.exception.db_triggers import (
    DuplicateIdempotencyKeyError,
    FanOnlyPurchaseError,
    ResaleCapExceededError,
    commit_or_raise,
    flush_or_raise,
)
from app.schema.identity import UserRole
from app.schema.marketplace import (
    ManagerOrderItemRead,
    ManagerOrderRead,
    ManagerOrdersPageRead,
    OrderStatus,
    PaymentCreate,
    PaymentGateway,
    PaymentStatus,
)
from app.schema.marketplace import ShippingStatus as SchemaShippingStatus
from app.schema.shared import AuditAction, AuditTarget, NotificationType
from app.services.marketplace.payment_service import PaymentService
from app.services.marketplace.product_service import ProductService
from app.services.shared import audit
from app.services.shared.notification_service import NotificationService
from app.utils.resale import RESALE_CAP_QUANTITY
from app.utils.tax import with_tax


class OrderService:

    @staticmethod
    def _lock_and_check(db: Session, user_id: uuid.UUID, payment_data: PaymentCreate) -> tuple[list[Cart], list[Product], int]:
        """Everything that can refuse a checkout. Returns the cart, its products (locked until the
        transaction ends) and the total. Doesn't commit."""
        user = db.get(Users, user_id)
        if not user or user.role != UserRole.fan:
            # Primary check; trg_orders_fan_only is the backstop.
            raise FanOnlyPurchaseError("Only fan accounts can check out")
        address = (db.query(ShippingAddress).filter(payment_data.shipping_address_id==ShippingAddress.id, ShippingAddress.user_id==user_id).first())
        if not address:
            raise AddressIdError("Invalid address id!")

        if db.query(Payment).filter(Payment.idempotency_key == payment_data.idempotency_key).first():
            raise DuplicateIdempotencyKeyError()

        # Before locking any product: a PayPal capture locks payment -> order -> products.
        OrderService._release_stale_paypal_orders(db, user_id)

        cart_items = db.query(Cart).filter(Cart.user_id==user_id).all()
        if not cart_items:
            raise CartItemError("No item in cart", code="cart_empty")
        total_amount = sum(with_tax(item.total_price) for item in cart_items)
        if payment_data.amount!=total_amount:
            raise PaymentAmountMismatch("Payment amount does not match cart total!")

        product_ids = [cart_item.product_id for cart_item in cart_items]
        # Held until commit. Every checkout touching one of these products queues here, so the
        # resale-cap and stock checks below read counts no concurrent checkout can still change.
        # populate_existing() makes the checks read the locked rows, not a stale identity-map copy.
        products = db.query(Product).filter(Product.id.in_(product_ids)).order_by(Product.id).with_for_update().populate_existing().all()

        # Deactivating a product empties it from carts, so this only catches one deactivated
        # between the cart read above and the lock.
        if any(not product.is_active for product in products):
            raise ProductUnavailableError("A product in your cart is no longer available")

        capped_product_ids = set(
            db.scalars(select(Product.id).filter(Product.id.in_(product_ids), Product.category.has(is_resale_capped=True)))
        )
        if capped_product_ids:
            past_qty = OrderService._units_already_ordered(db, user_id, capped_product_ids)
            for item in cart_items:
                if item.product_id in capped_product_ids and past_qty.get(item.product_id, 0) + item.quantity > RESALE_CAP_QUANTITY:
                    raise ResaleCapExceededError(f"product_id={item.product_id} would exceed the {RESALE_CAP_QUANTITY}-unit resale cap")

        for product in products:
            item = next((cart_item for cart_item in cart_items if cart_item.product_id == product.id), None)
            if product.quantity < item.quantity:
                raise InsufficientStockError("Insufficient Stock")

        return cart_items, products, total_amount

    @staticmethod
    def checkout(db:Session, user_id:uuid.UUID, payment_data:PaymentCreate) -> Order:
        paypal_order = None
        if payment_data.gateway == PaymentGateway.paypal:
            OrderService._lock_and_check(db, user_id, payment_data)  # dry run: refuse before asking PayPal
            paypal_order = PaymentService.open_paypal_order(db, payment_data)
        cart_items, products, total_amount = OrderService._lock_and_check(db, user_id, payment_data)
        product_ids = [cart_item.product_id for cart_item in cart_items]

        order = Order(user_id=user_id, shipping_address_id=payment_data.shipping_address_id, total_price=total_amount)
        db.add(order)
        flush_or_raise(db)
        # PaymentService.create_payment creates the ShippingStatus row.

        for item in cart_items:
        # Line-item prices are tax-inclusive, matching total_amount.
            order_item = OrderItem(
                order_id=order.id,
                product_id=item.product_id,
                quantity=item.quantity,
                price=with_tax(item.price),
                # Taxed per line, like total_amount, so the lines add up to what is charged.
                line_total=with_tax(item.total_price),
            )
            db.add(order_item)
        flush_or_raise(db)

        payment = PaymentService.create_payment(db, user_id, order, payment_data, paypal_order)
        if not payment:
            raise UnsupportedGatewayError("Unsupported payment gateway!")

        if payment.status == PaymentStatus.success:
            for product in products:
                item = next((cart_item for cart_item in cart_items if cart_item.product_id == product.id), None)
                product.quantity-=item.quantity
            db.query(Cart).filter(Cart.user_id==payment.user_id, Cart.product_id.in_(product_ids)).delete()
            NotificationService.create_notification(db, user_id, NotificationType.order_confirmation, order_id=order.id)

        commit_or_raise(db)
        if payment.status == PaymentStatus.success:
            # Stock changed: clear both the list pages and the product detail pages.
            CacheInvalidation.delete_cached_products()
            CacheInvalidation.delete_cached_product_details()
        db.refresh(order)
        return order

    @staticmethod
    def _release_stale_paypal_orders(db: Session, user_id: uuid.UUID) -> None:
        """Cancel this fan's own unfinished PayPal orders when they check out again,
        so abandoned attempts stop piling up in their order history and on the manager orders page.
        An order whose capture has no answer yet can't be cancelled, and its items are still in the
        cart: refuse, or they could be paid for twice. One held for review has left the cart.
        Doesn't commit: checkout commits once at the end.
        """
        payments = (
            db.query(Payment)
            .filter(
                Payment.user_id == user_id,
                Payment.payment_gateway == PaymentGateway.paypal,
                Payment.status == PaymentStatus.pending,
            )
            .join(Order, Payment.order_id == Order.id)
            .filter(Order.status == OrderStatus.pending)
            .with_for_update(of=Payment)
            .all()
        )
        for payment in payments:
            if not payment.capture_in_progress:
                PaymentService.cancel_pending_paypal_payment(db, payment)
            elif payment.pg_payment_id is None:
                raise PaymentInProgressError("Your last payment is still being processed")
        return None

    @staticmethod
    def _units_already_ordered(db: Session, user_id: uuid.UUID, product_ids: set[uuid.UUID]) -> dict[uuid.UUID, int]:
        """Units of each product in `product_ids` that this fan already has on order, for the resale
        cap. Counts every order that still stands: confirmed, and pending (a pending PayPal order
        reserves its units, so several of them can't all be captured past the cap). Doesn't count a
        cancelled order: a declined payment, or a PayPal checkout the fan backed out of. A product
        the fan never ordered is absent from the result.
        """
        # Mirrors fn_enforce_resale_cap, the DB backstop: the two must count the same orders.
        return dict(
            db.query(OrderItem.product_id, func.sum(OrderItem.quantity))
            .join(Order)
            .filter(
                Order.user_id == user_id,
                OrderItem.product_id.in_(product_ids),
                Order.status != OrderStatus.cancelled,
            )
            .group_by(OrderItem.product_id)
            .all()
        )

    @staticmethod
    def fetch_placed_order(db:Session, user_id:uuid.UUID) -> list[Order]:
        order = (
            db.query(Order)
            .filter(Order.user_id==user_id)
            .options(selectinload(Order.items).selectinload(OrderItem.order_product))
            .all()
        )
        return order

    @staticmethod
    def fetch_single_placed_order(db:Session, user_id:uuid.UUID, order_id:uuid.UUID) -> Order | None:
        return (
            db.query(Order)
            .filter(Order.id==order_id, Order.user_id==user_id)
            .options(selectinload(Order.items).selectinload(OrderItem.order_product))
            .first()
        )

    # Not reachable: no route calls it. It doesn't restock, refund, or bust the product cache, so
    # it stays unregistered until it does.
    @staticmethod
    def cancel_placed_order(db:Session, user_id:uuid.UUID, order_id:uuid.UUID) -> Order:
        order = OrderService.fetch_single_placed_order(db, user_id, order_id)
        if not order:
            raise NotFoundError("Order not found")
        if not order.shippingstatus or order.shippingstatus.status not in (SchemaShippingStatus.pending, SchemaShippingStatus.processing):
            raise BadRequestError("Order is already shipped and cannot be cancelled", code="order_already_shipped")
        order.status = OrderStatus.cancelled
        order.shippingstatus.status = SchemaShippingStatus.cancelled
        db.commit()
        db.refresh(order)
        return order

    @staticmethod
    def get_user_shipping_status(db:Session, user_id:uuid.UUID, order_id:uuid.UUID) -> ShippingStatus | None:
        order = db.query(Order).filter(Order.user_id==user_id, Order.id==order_id).options(selectinload(Order.shippingstatus)).first()
        return order.shippingstatus if order else None

    @staticmethod
    def _require_paid(order: Order) -> None:
        # A PayPal order has a pending shipping status from checkout on, before it is captured;
        # only a confirmed order has been paid for.
        if order.status != OrderStatus.confirmed:
            raise BadRequestError("Order has not been paid and cannot be shipped", code="order_not_paid")

    @staticmethod
    def update_shipping_status(db:Session, new_status:SchemaShippingStatus, order_id:uuid.UUID, actor:Users) -> ShippingStatus:
        order_shippingstatus = db.query(ShippingStatus).filter(ShippingStatus.order_id==order_id).first()
        if not order_shippingstatus:
            raise NotFoundError("Order not found")
        if order_shippingstatus.status == SchemaShippingStatus.cancelled:
            raise BadRequestError("Order is cancelled and its shipping status can no longer be updated", code="order_cancelled")
        # Cancelling is allowed for an unpaid order; every other status moves it toward delivery.
        if new_status != SchemaShippingStatus.cancelled:
            OrderService._require_paid(order_shippingstatus.orderid)
        if order_shippingstatus.status != new_status:
            # Platform-wide: an order can hold several companies' products.
            audit.record(db, actor, AuditAction.order_status_overridden, AuditTarget.order, order_id, company_id=None,
                         changes=audit.diff({"shipping_status": order_shippingstatus.status}, {"shipping_status": new_status}))
        order_shippingstatus.status = new_status
        # Set explicitly; server_onupdate isn't backed by a DB trigger.
        order_shippingstatus.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(order_shippingstatus)
        return order_shippingstatus

    # --- manager "Ship" button: moves pending/processing -> shipped, only for orders containing one
    # of the caller's company's products (ownerless products are no company's). Admins are
    # unrestricted, and the products are only looked up for anyone else.

    @staticmethod
    def _may_ship(db: Session, order: Order, current_user: Users) -> bool:
        principal = as_principal(current_user)
        if principal.is_admin:
            return True
        if not principal.has(Permission.order_fulfil):
            return False
        product_ids = {item.product_id for item in order.items}
        products = db.query(Product).filter(Product.id.in_(product_ids)).all()
        company_by_product = ProductService.resolve_product_company_ids(db, products)
        return any(is_allowed(principal, Permission.order_fulfil, company_id) for company_id in company_by_product.values())

    @staticmethod
    def ship_order(db: Session, order_id: uuid.UUID, current_user: Users) -> Order:
        order = (
            db.query(Order)
            .filter(Order.id == order_id)
            .options(selectinload(Order.items), selectinload(Order.shippingstatus))
            .first()
        )
        if not order:
            raise NotFoundError("Order not found")
        if not OrderService._may_ship(db, order, current_user):
            raise ForbiddenError("Managers can only ship orders containing their own company's products")
        OrderService._require_paid(order)
        if not order.shippingstatus or order.shippingstatus.status not in (SchemaShippingStatus.pending, SchemaShippingStatus.processing):
            current = order.shippingstatus.status.value if order.shippingstatus else "unknown"
            raise BadRequestError(f"Order cannot be marked shipped from its current status ({current})", code="invalid_shipping_transition")
        order.shippingstatus.status = SchemaShippingStatus.shipped
        order.shippingstatus.updated_at = datetime.now(timezone.utc)
        NotificationService.create_notification(db, order.user_id, NotificationType.order_shipped, order_id=order.id)
        db.commit()
        db.refresh(order)
        return order

    # --- manager/admin orders page. An order belongs to a company if it contains one of that
    # company's products (resolved via album_details/merch_details). Ownerless products belong to
    # the platform: they count only on an admin's page (include_ownerless).

    @staticmethod
    def _company_products_query(db: Session, company_id: uuid.UUID | None, include_ownerless: bool) -> Query:
        """(id, name) of the products a company's orders may show: its own, plus the ownerless
        ones when include_ownerless (all of them when company_id is None). The owner is the detail
        row's idol, else its group."""
        query = db.query(Product.id, Product.name)
        if company_id is None:
            return query
        details = union_all(
            select(AlbumDetail.product_id, AlbumDetail.idol_id, AlbumDetail.group_id),
            select(MerchDetail.product_id, MerchDetail.idol_id, MerchDetail.group_id),
        ).subquery()
        owner = case(
            (details.c.idol_id.isnot(None), Idol.company_id),
            (details.c.group_id.isnot(None), Group.company_id),
            else_=None,
        )
        owned = or_(owner == company_id, owner.is_(None)) if include_ownerless else owner == company_id
        return (
            query.outerjoin(details, details.c.product_id == Product.id)
            .outerjoin(Idol, Idol.id == details.c.idol_id)
            .outerjoin(Group, Group.id == details.c.group_id)
            .filter(owned)
        )

    @staticmethod
    def get_manager_orders_page(db: Session, company_id: uuid.UUID | None, page: int = 1, limit: int = 10, *, include_ownerless: bool) -> ManagerOrdersPageRead:
        relevant = OrderService._company_products_query(db, company_id, include_ownerless)
        visible = db.query(Order.id).filter(
            Order.id.in_(db.query(OrderItem.order_id).filter(OrderItem.product_id.in_(relevant.with_entities(Product.id).scalar_subquery())))
        )
        total = visible.count()
        offset = (page - 1) * limit
        orders = (
            db.query(Order)
            .filter(Order.id.in_(visible.scalar_subquery()))
            .options(selectinload(Order.items), selectinload(Order.user_item), selectinload(Order.shippingstatus))
            .order_by(Order.created_at.desc())
            .offset(offset)
            .limit(limit)
            .all()
        )

        # Only the products on this page's lines are loaded.
        page_product_ids = {item.product_id for order in orders for item in order.items}
        names = dict(relevant.filter(Product.id.in_(page_product_ids)).all()) if page_product_ids else {}
        relevant_ids = set(names)
        data = []
        for order in orders:
            # Only this company's line items are shown.
            items = [item for item in order.items if item.product_id in relevant_ids]
            data.append(ManagerOrderRead(
                id=order.id,
                buyer_name=order.user_item.name if order.user_item else "",
                buyer_email=order.user_item.email if order.user_item else "",
                status=order.status,
                created_at=order.created_at,
                items=[
                    ManagerOrderItemRead(
                        product_id=item.product_id,
                        product_name=names[item.product_id],
                        quantity=item.quantity,
                        price=item.price,
                    )
                    for item in items
                ],
                company_total=sum(item.line_total for item in items),
                shippingstatus=order.shippingstatus,
            ))

        return ManagerOrdersPageRead(page=page, limit=limit, count=total, data=data)

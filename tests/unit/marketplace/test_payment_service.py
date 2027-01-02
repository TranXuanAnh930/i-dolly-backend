import uuid
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

# ───────────────────────────────────────────────────────────────
# Id sentinels — plain MagicMock-based unit tests (no real DB), so any
# distinct UUIDs work: DEFAULT_ID stands in for "the id under test",
# OTHER_ID for "a second, different row", MISSING_ID for "doesn't exist".
# ───────────────────────────────────────────────────────────────

DEFAULT_ID = uuid.uuid4()
OTHER_ID = uuid.uuid4()
MISSING_ID = uuid.uuid4()

# ───────────────────────────────────────────────────────────────
# Payment Service Tests (mock gateway only — real gateway integration is
# deferred to a later phase)
# ───────────────────────────────────────────────────────────────

class TestPaymentService:

    def test_create_mock_payment_success(self):
        from app.schema.marketplace import PaymentCreate, PaymentGateway
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        def _refresh(obj):
            obj.id = DEFAULT_ID
            obj.created_at = datetime.now(timezone.utc)
            obj.updated_at = datetime.now(timezone.utc)
        db.refresh.side_effect = _refresh
        order = MagicMock()
        order.id = DEFAULT_ID
        order.user_id = DEFAULT_ID
        order.total_price = 1000
        data = PaymentCreate(amount=1000, shipping_address_id=DEFAULT_ID, gateway=PaymentGateway.mock, simulate_succ=True, idempotency_key=uuid.uuid4())

        result = PaymentService.create_payment(db, DEFAULT_ID, order, data)
        assert result is not False
        db.add.assert_called()
        # Deliberately does not commit (payment_service.create_payment's own
        # comment) — the caller commits once, alongside the order/shipment
        # writes it made in the same transaction.
        db.flush.assert_called()

    def test_create_mock_payment_failure(self):
        from app.schema.marketplace import PaymentCreate, PaymentGateway
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        def _refresh(obj):
            obj.id = DEFAULT_ID
            obj.created_at = datetime.now(timezone.utc)
            obj.updated_at = datetime.now(timezone.utc)
        db.refresh.side_effect = _refresh
        order = MagicMock()
        order.id = DEFAULT_ID
        data = PaymentCreate(amount=1000, shipping_address_id=DEFAULT_ID, gateway=PaymentGateway.mock, simulate_succ=False, idempotency_key=uuid.uuid4())

        # simulate_succ=False still returns the (failed-status) Payment row —
        # only an unsupported gateway returns False.
        result = PaymentService.create_payment(db, DEFAULT_ID, order, data)
        assert result is not False

    def test_fetch_payment_status_found(self):
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        mock_payment = MagicMock()
        db.query().filter().first.return_value = mock_payment

        result = PaymentService.fetch_payment_status(db, DEFAULT_ID, DEFAULT_ID)
        assert result == mock_payment

    def test_fetch_payment_status_not_found(self):
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        db.query().filter().first.return_value = None

        result = PaymentService.fetch_payment_status(db, DEFAULT_ID, MISSING_ID)
        assert result is None

    def test_fetch_all_payments(self):
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        db.query().filter().all.return_value = [MagicMock(), MagicMock()]

        result = PaymentService.fetch_all_payments(db, DEFAULT_ID)
        assert len(result) == 2

    def test_fetch_all_payments_empty(self):
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        db.query().filter().all.return_value = []

        result = PaymentService.fetch_all_payments(db, DEFAULT_ID)
        assert result == []

    def test_create_payment_paypal_gateway(self):
        from app.schema.marketplace import PaymentCreate, PaymentGateway
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        order = MagicMock()
        order.id = DEFAULT_ID
        data = PaymentCreate(amount=1000, shipping_address_id=DEFAULT_ID, gateway=PaymentGateway.paypal, idempotency_key=uuid.uuid4())

        paypal_order = {"id": "PAYPAL-ORDER-1", "links": [{"rel": "approve", "href": "https://paypal.example/approve"}]}
        with patch("app.services.marketplace.payment_service.create_order") as mock_create_order:
            result = PaymentService.create_payment(db, DEFAULT_ID, order, data, paypal_order)

        mock_create_order.assert_not_called()  # the caller made it, before taking any lock
        assert result.pg_order_id == "PAYPAL-ORDER-1"
        assert result.pg_approval_url == "https://paypal.example/approve"
        db.flush.assert_called_once()

    def test_fetch_ticket_payment_status_found(self):
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        mock_payment = MagicMock()
        db.query().filter().first.return_value = mock_payment

        result = PaymentService.fetch_ticket_payment_status(db, DEFAULT_ID, DEFAULT_ID)
        assert result == mock_payment

    def test_fetch_ticket_payment_status_not_found(self):
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        db.query().filter().first.return_value = None

        result = PaymentService.fetch_ticket_payment_status(db, DEFAULT_ID, MISSING_ID)
        assert result is None

    def test_create_ticket_payment_mock_success(self):
        from app.schema.events import TicketCheckoutCreate
        from app.schema.marketplace import PaymentGateway
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        ticket = MagicMock()
        ticket.id = DEFAULT_ID
        ticket.ticket_type.sale_method = "direct"
        data = TicketCheckoutCreate(
            ticket_type_id=DEFAULT_ID, amount=50, gateway=PaymentGateway.mock,
            simulate_succ=True, idempotency_key=uuid.uuid4(),
        )

        result = PaymentService.create_ticket_payment(db, DEFAULT_ID, ticket, data)

        assert ticket.status == "paid"
        added = [c.args[0] for c in db.add.call_args_list]
        assert [type(a).__name__ for a in added] == ["DomainEvent", "Payment"]  # the sale, then the payment
        assert added[0].event_type == "ticket.paid"
        db.flush.assert_called_once()
        assert result.ticket_id == DEFAULT_ID

    def test_create_ticket_payment_mock_declined_direct_cancels_ticket(self):
        from app.schema.events import TicketCheckoutCreate
        from app.schema.marketplace import PaymentGateway
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        ticket = MagicMock()
        ticket.id = DEFAULT_ID
        ticket.ticket_type.sale_method = "direct"
        data = TicketCheckoutCreate(
            ticket_type_id=DEFAULT_ID, amount=50, gateway=PaymentGateway.mock,
            simulate_succ=False, idempotency_key=uuid.uuid4(),
        )

        PaymentService.create_ticket_payment(db, DEFAULT_ID, ticket, data)

        assert ticket.status == "cancelled"

    def test_create_ticket_payment_mock_declined_lottery_leaves_ticket_status(self):
        """A declined payment for a *won* lottery ticket doesn't cancel it —
        the fan can retry paying before their deadline lapses; only a
        direct-sale decline cancels immediately (payment_service.py's own
        branch)."""
        from app.schema.events import WonTicketCheckoutCreate
        from app.schema.marketplace import PaymentGateway
        from app.services.marketplace.payment_service import PaymentService

        db = MagicMock()
        ticket = MagicMock()
        ticket.id = DEFAULT_ID
        ticket.status = "pending_payment"
        ticket.ticket_type.sale_method = "lottery"
        data = WonTicketCheckoutCreate(amount=50, gateway=PaymentGateway.mock, simulate_succ=False, idempotency_key=uuid.uuid4())

        PaymentService.create_ticket_payment(db, DEFAULT_ID, ticket, data)

        assert ticket.status == "pending_payment"  # untouched

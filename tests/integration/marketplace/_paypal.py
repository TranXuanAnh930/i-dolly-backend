"""A PayPal that remembers. Not a test module (leading underscore).

It stands in for PayPal's HTTP API (httpx.post/get inside app/utils/paypal_client.py), so request
ids, error bodies and timeouts are real. It keeps every order and counts the times it took money,
which is what the tests compare our database with.
"""
import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient
from sqlalchemy import event

from app.db.models.events import DirectSaleCampaign, Ticket, TicketType
from app.db.models.marketplace import Cart, Order, Payment, Product
from app.db.session import engine
from app.services.marketplace.payment_goods import PaymentGoods
from app.services.marketplace.paypal_capture_service import PaypalCaptureService
from app.utils.tax import with_tax
from main import app
from tests.conftest import fake_redis
from tests.integration._concurrency import db_session

client = TestClient(app)


def _short_lock_timeout(connection) -> None:
    connection.exec_driver_sql("SET LOCAL lock_timeout = '3s'")


class FakePaypal:
    def __init__(self):
        self.orders: dict[str, dict] = {}
        self.charges: dict[str, int] = {}      # order id -> times the money was taken
        self.creates: list[str] = []           # request ids of create calls
        self.captures: list[tuple[str, str]] = []  # (order id, request id) of capture calls
        self.lookups: list[str] = []
        self.down = False                      # every call fails to connect
        self.next_capture: str | None = None   # how the next capture behaves, see _capture
        self.while_waiting = None              # called while the caller waits for an answer
        self._created_by_request: dict[str, str] = {}
        self._captured_by_request: dict[str, str] = {}

    @contextmanager
    def running(self):
        # A lock that is never released fails the test after 3 seconds instead of hanging it.
        event.listen(engine, "begin", _short_lock_timeout)
        try:
            with patch("app.utils.paypal_client.httpx.post", side_effect=self._post), \
                 patch("app.utils.paypal_client.httpx.get", side_effect=self._get), \
                 patch("app.utils.paypal_client.get_access_token", return_value="token"):
                yield self
        finally:
            event.remove(engine, "begin", _short_lock_timeout)

    # --- what the fan, or PayPal's own staff, does

    def approve(self, order_id: str) -> None:
        if self.orders[order_id]["status"] == "CREATED":
            self.orders[order_id]["status"] = "APPROVED"

    def capture_outside_our_app(self, order_id: str) -> None:
        """The money was taken, but we never recorded even trying."""
        self._take(order_id)

    def decide_held(self, order_id: str, status: str) -> None:
        """A held capture is COMPLETED or DECLINED after all."""
        self.orders[order_id]["capture"]["status"] = status
        if status == "COMPLETED":
            self.charges[order_id] = self.charges.get(order_id, 0) + 1

    def charged(self, order_id: str) -> int:
        return self.charges.get(order_id, 0)

    # --- HTTP

    def _wait(self) -> None:
        if self.while_waiting:
            self.while_waiting()

    def _post(self, url, headers=None, json=None, **_):
        request = httpx.Request("POST", url)
        if self.down:
            raise httpx.ConnectError("PayPal is down", request=request)
        request_id = (headers or {}).get("PayPal-Request-Id")
        if url.endswith("/verify-webhook-signature"):
            return httpx.Response(200, json={"verification_status": "SUCCESS"}, request=request)
        if url.endswith("/capture"):
            return self._capture(url.split("/")[-2], request_id, request)
        return self._create(json["purchase_units"][0]["amount"]["value"], request_id, request)

    def _get(self, url, **_):
        request = httpx.Request("GET", url)
        if self.down:
            raise httpx.ConnectError("PayPal is down", request=request)
        order_id = url.split("/")[-1]
        self.lookups.append(order_id)
        self._wait()
        if order_id not in self.orders:
            return httpx.Response(404, json={"name": "RESOURCE_NOT_FOUND"}, request=request)
        return httpx.Response(200, json=self._body(order_id), request=request)

    def _create(self, amount, request_id, request):
        self.creates.append(request_id)
        self._wait()
        order_id = self._created_by_request.get(request_id) if request_id else None
        if order_id is None:
            order_id = f"PAYPAL-{uuid.uuid4()}"
            self.orders[order_id] = {"status": "CREATED", "amount": amount, "capture": None}
            if request_id:
                self._created_by_request[request_id] = order_id
        return httpx.Response(201, json=self._body(order_id), request=request)

    def _capture(self, order_id, request_id, request):
        """`next_capture`: None works; "lost" takes the money but the answer never arrives; "timeout"
        does neither; "hold" keeps it for review; a number is that HTTP error; anything else is a
        refusal with that issue."""
        behaviour, self.next_capture = self.next_capture, None
        self.captures.append((order_id, request_id))
        self._wait()
        if request_id and self._captured_by_request.get(request_id) == order_id:
            return httpx.Response(201, json=self._body(order_id), request=request)
        if behaviour == "timeout":
            raise httpx.ReadTimeout("no answer", request=request)
        if isinstance(behaviour, int):
            return httpx.Response(behaviour, json={"name": "ERROR"}, request=request)
        if behaviour not in (None, "lost", "hold"):
            return self._refuse(behaviour, request)
        if self.orders[order_id]["capture"]:
            return self._refuse("ORDER_ALREADY_CAPTURED", request)
        if self.orders[order_id]["status"] != "APPROVED":
            return self._refuse("ORDER_NOT_APPROVED", request)
        self._take(order_id, held=behaviour == "hold")
        if request_id:
            self._captured_by_request[request_id] = order_id
        if behaviour == "lost":
            raise httpx.ReadTimeout("no answer", request=request)
        return httpx.Response(201, json=self._body(order_id), request=request)

    def _take(self, order_id, held=False):
        self.orders[order_id]["status"] = "COMPLETED"
        self.orders[order_id]["capture"] = {"id": f"CAPTURE-{uuid.uuid4()}", "status": "PENDING" if held else "COMPLETED"}
        if not held:
            self.charges[order_id] = self.charges.get(order_id, 0) + 1

    @staticmethod
    def _refuse(issue, request):
        return httpx.Response(422, json={"name": "UNPROCESSABLE_ENTITY", "details": [{"issue": issue}]}, request=request)

    def _body(self, order_id):
        order = self.orders[order_id]
        unit = {"amount": {"currency_code": "JPY", "value": order["amount"]}}
        if order["capture"]:
            unit["payments"] = {"captures": [dict(order["capture"])]}
        return {"id": order_id, "status": order["status"], "purchase_units": [unit],
                "links": [{"rel": "payer-action", "href": f"https://paypal.example/approve?token={order_id}"}]}


class Shop:
    """One concert (a direct-sale and a lottery tier) and one product, driven over HTTP like the
    frontend does. Every checkout returns its PayPal order id, already approved unless told not to."""

    def __init__(self, seed, paypal: FakePaypal, seats: int = 100, stock: int = 10):
        self.seed, self.paypal = seed, paypal
        self.concert = seed.concert(seed.company().id, seed.venue().id)
        self.direct = seed.ticket_type(self.concert.id, sale_method="direct")
        self.lottery = seed.ticket_type(self.concert.id, sale_method="lottery")
        self.direct.total_quantity = seats
        self.lottery.sold_quantity = 1  # the draw counted the win
        now = datetime.now(timezone.utc)
        seed.save(DirectSaleCampaign(ticket_type_id=self.direct.id, sale_start_at=now - timedelta(days=1),
                                     sale_end_at=now + timedelta(days=30)))
        self.product = seed.product(seed.category().id, price=1000, quantity=stock)
        self.fan = seed.user("fan")
        self.addresses: dict = {}
        self.direct_id, self.lottery_id, self.product_id = self.direct.id, self.lottery.id, self.product.id
        self.ticket_price, self.win_price = with_tax(self.direct.price), with_tax(self.lottery.price)
        self._release_connection()

    def _release_connection(self) -> None:
        """Tests count open connections, so this fixture's own must not be one of them."""
        self.seed.db.rollback()

    def _post(self, url, fan=None, json=None):
        headers = self.seed.headers(fan or self.fan)
        self._release_connection()
        for key in fake_redis.scan_iter("rate:*"):
            fake_redis.delete(key)
        return client.post(url, json=json, headers=headers)

    def _started(self, response, approve):
        assert response.status_code == 200, response.text
        kind = "order_id" if "shipping_address_id" in response.json() or "total_price" in response.json() else "ticket_id"
        with db_session() as db:
            pg_order_id = db.query(Payment.pg_order_id).filter(getattr(Payment, kind) == response.json()["id"]) \
                .order_by(Payment.created_at.desc()).limit(1).scalar()
        if approve:
            self.paypal.approve(pg_order_id)
        return pg_order_id

    # --- checkouts

    def try_ticket(self, fan=None, key=None):
        return self._post("/tickets/checkout", fan, {
            "ticket_type_id": str(self.direct_id), "amount": self.ticket_price, "gateway": "paypal",
            "simulate_succ": None, "idempotency_key": str(key or uuid.uuid4())})

    def ticket(self, fan=None, approve=True) -> str:
        return self._started(self.try_ticket(fan), approve)

    def fill_cart(self, fan=None, units=2) -> None:
        response = self._post("/cart/add_cart", fan, {"product_id": str(self.product_id), "quantity": units})
        assert response.status_code == 200, response.text

    def try_order(self, fan=None, units=2, key=None):
        fan = fan or self.fan
        if fan.id not in self.addresses:
            self.addresses[fan.id] = str(self.seed.address(fan.id).id)
        return self._post("/order/checkout", fan, {
            "amount": with_tax(1000 * units), "shipping_address_id": self.addresses[fan.id], "gateway": "paypal",
            "simulate_succ": None, "idempotency_key": str(key or uuid.uuid4())})

    def order(self, fan=None, units=2, approve=True) -> str:
        self.fill_cart(fan, units)
        return self._started(self.try_order(fan, units), approve)

    def win(self, fan=None):
        """An unpaid lottery win, as the draw leaves it."""
        return self.seed.save(Ticket(
            ticket_type_id=self.lottery_id, user_id=(fan or self.fan).id, status="pending_payment",
            payment_deadline_at=datetime.now(timezone.utc) + timedelta(hours=48))).id

    def try_win(self, ticket_id, fan=None):
        return self._post(f"/tickets/{ticket_id}/checkout", fan, {
            "amount": self.win_price, "gateway": "paypal", "simulate_succ": None, "idempotency_key": str(uuid.uuid4())})

    def pay_win(self, ticket_id, fan=None) -> str:
        return self._started(self.try_win(ticket_id, fan), approve=True)

    def start(self, kind: str) -> str:
        """An approved checkout of the given kind: ticket, order or win."""
        return self.pay_win(self.win()) if kind == "win" else getattr(self, kind)()

    # --- afterwards

    def capture(self, pg_order_id, fan=None):
        return self._post(f"/payment/paypal/capture/{pg_order_id}", fan)

    def cancel(self, pg_order_id, fan=None):
        return self._post(f"/payment/paypal/cancel/{pg_order_id}", fan)

    def webhook(self, event_type, pg_order_id):
        resource = {"id": pg_order_id} if event_type.startswith("CHECKOUT.") \
            else {"id": "CAPTURE-X", "supplementary_data": {"related_ids": {"order_id": pg_order_id}}}
        self._release_connection()
        return client.post("/payment/paypal/webhook", json={"event_type": event_type, "resource": resource},
                           headers={f"paypal-{h}": "x" for h in ("transmission-id", "transmission-time", "cert-url",
                                                                 "auth-algo", "transmission-sig")})

    # --- what the database says

    def payment(self, pg_order_id) -> Payment:
        with db_session() as db:
            return db.query(Payment).filter(Payment.pg_order_id == pg_order_id).one()

    def paid_for(self, pg_order_id) -> str:
        """Status of the ticket or order behind a payment."""
        with db_session() as db:
            payment = db.query(Payment).filter(Payment.pg_order_id == pg_order_id).one()
            goods = db.get(Ticket, payment.ticket_id) if payment.ticket_id else db.get(Order, payment.order_id)
            return goods.status.value

    def seats_taken(self, lottery=False) -> int:
        with db_session() as db:
            return db.get(TicketType, self.lottery_id if lottery else self.direct_id).sold_quantity

    def stock(self) -> int:
        with db_session() as db:
            return db.get(Product, self.product_id).quantity

    def cart_size(self, fan=None) -> int:
        with db_session() as db:
            return db.query(Cart).filter(Cart.user_id == (fan or self.fan).id).count()

    def reserved(self, kind: str) -> bool:
        """Whether this shop's one checkout of `kind` holds its seat or stock. A win always does."""
        if kind == "win":
            return self.seats_taken(lottery=True) == 1
        return self.seats_taken() == 1 if kind == "ticket" else self.stock() == 8

    def claim_by_hand(self, pg_order_id) -> uuid.UUID:
        """Leave a payment as a claim without an answer does, without using _claim. Returns its id."""
        with db_session() as db:
            payment = db.query(Payment).filter(Payment.pg_order_id == pg_order_id).one()
            PaymentGoods.lock(db, payment).reserve()
            payment.capture_started_at = datetime.now(timezone.utc)
            payment_id = payment.id
            db.commit()
            return payment_id

    def claimed_minutes_ago(self, pg_order_id, minutes) -> None:
        """Move a claim into the past."""
        with db_session() as db:
            db.query(Payment).filter(Payment.pg_order_id == pg_order_id).update(
                {"capture_started_at": datetime.now(timezone.utc) - timedelta(minutes=minutes)})
            db.commit()


def run_job(now=None) -> int:
    with db_session() as db:
        return PaypalCaptureService.reconcile_waiting(db, now)


def open_connections() -> int:
    return engine.pool.checkedout()

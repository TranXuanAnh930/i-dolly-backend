import random
from datetime import datetime, timedelta, timezone

import pytest

from app.db.models.events import Ticket
from app.db.models.marketplace import Order, OrderItem, Payment
from app.exception.common import CodedError
from app.services.marketplace.payment_goods import PaymentGoods
from app.services.marketplace.payment_service import PaymentService
from app.services.marketplace.paypal_capture_service import PaypalCaptureService
from tests.integration._concurrency import db_session
from tests.integration.marketplace._paypal import FakePaypal, Shop, run_job

# ───────────────────────────────────────────────────────────────
# PayPal's books against ours. Whatever happens on the way, once the reconcile job has run:
#   - a fan was charged if and only if their payment is confirmed;
#   - nobody was charged twice for the same thing;
#   - seats and stock gone = what was paid for, plus what is still reserved.
# First with our process dying at each point of a capture, then with random sequences of events.
# ───────────────────────────────────────────────────────────────


class ProcessDied(BaseException):
    """Not an Exception, so nothing in the app can handle it: like a kill or a power cut."""


@pytest.fixture
def paypal():
    with FakePaypal().running() as fake:
        yield fake


def check_books(shop, paypal, settled):
    with db_session() as db:
        payments = db.query(Payment).filter(Payment.pg_order_id.in_(list(paypal.orders))).all()
        units = {order_id: quantity for order_id, quantity in db.query(OrderItem.order_id, OrderItem.quantity)}
        direct = {row[0] for row in db.query(Ticket.id).filter(Ticket.ticket_type_id == shop.direct_id)}
        seats = stock = 0
        for payment in payments:
            charged, paid = paypal.charged(payment.pg_order_id), payment.status.value == "success"
            assert charged <= 1, f"{payment.pg_order_id} was charged {charged} times"
            assert not paid or charged == 1, f"{payment.pg_order_id} is confirmed but was never charged"
            assert not charged or paid or payment.capture_in_progress, f"{payment.pg_order_id} was charged but ended {payment.status}"
            if settled:
                assert not payment.capture_in_progress, f"{payment.pg_order_id} is still waiting"
            goods = db.get(Ticket, payment.ticket_id) if payment.ticket_id else db.get(Order, payment.order_id)
            assert paid == (goods.status.value in ("paid", "confirmed") and (goods.payment_id == payment.id if payment.ticket_id else True))
            if paid or payment.capture_in_progress:
                if payment.order_id:
                    stock += units[payment.order_id]
                elif payment.ticket_id in direct:
                    seats += 1
        paid_tickets = [p.ticket_id for p in payments if p.ticket_id and p.status.value == "success"]
        assert len(paid_tickets) == len(set(paid_tickets)), "a ticket was paid for twice"
    assert shop.seats_taken() == seats
    assert shop.stock() == shop.initial_stock - stock


# ─── our process dies ──────────────────────────────────────────

def dies(*_, **__):
    raise ProcessDied


@pytest.mark.parametrize("kind", ["ticket", "order", "win"])
@pytest.mark.parametrize("point", ["before the claim is saved", "before PayPal hears from us", "after PayPal took the money", "while settling"])
def test_a_crash_at_any_point_is_repaired_by_the_job(seed, paypal, monkeypatch, kind, point):
    shop = Shop(seed, paypal)
    shop.initial_stock = 10
    pg_order_id = shop.start(kind)

    with monkeypatch.context() as broken:
        if point == "before the claim is saved":
            broken.setattr(PaymentGoods, "reserve", dies)
        elif point == "before PayPal hears from us":
            broken.setattr(paypal, "while_waiting", dies)
        elif point == "after PayPal took the money":
            real = paypal._take
            broken.setattr(paypal, "_take", lambda *a, **k: (real(*a, **k), dies()))
        else:
            broken.setattr(PaymentGoods, "deliver", dies)
        with db_session() as db, pytest.raises(ProcessDied):
            PaypalCaptureService.finalize(db, pg_order_id)

    check_books(shop, paypal, settled=False)
    run_job(datetime.now(timezone.utc) + timedelta(minutes=3))
    if point == "before the claim is saved":
        assert shop.payment(pg_order_id).status.value == "pending"  # nothing happened yet
        assert shop.capture(pg_order_id).json()["status"] == "success"  # so the fan can just retry
    assert shop.payment(pg_order_id).status.value == "success"
    check_books(shop, paypal, settled=True)


# ─── random sequences ──────────────────────────────────────────

@pytest.mark.parametrize("number", range(12))
def test_random_sequences_of_events_keep_the_books_equal(seed, paypal, number):
    rng = random.Random(number)
    shop = Shop(seed, paypal, seats=3, stock=9)
    shop.initial_stock = 9
    fans = [seed.user("fan") for _ in range(4)]
    wins = {fan.id: shop.win(fan) for fan in fans[:2]}
    started, steps = [], []

    def checkout():
        kind, fan = rng.choice(["ticket", "order", "win"]), rng.choice(fans)
        if kind == "win" and fan.id not in wins:
            return
        if kind == "ticket":
            response = shop.try_ticket(fan)
        elif kind == "win":
            response = shop.try_win(wins[fan.id], fan)
        else:
            if not shop.cart_size(fan):
                shop.fill_cart(fan, 2)
            response = shop.try_order(fan, 2)
        if response.status_code == 200:
            started.append((shop._started(response, approve=rng.random() < 0.85), fan))

    def capture():
        pg_order_id, fan = rng.choice(started)
        paypal.next_capture = rng.choice([None, None, "lost", "lost", "timeout", "hold", 500, "INSTRUMENT_DECLINED"])
        response = shop.capture(pg_order_id, fan)
        paypal.next_capture = None
        assert response.status_code in (200, 404, 409), response.text

    def cancel():
        pg_order_id, fan = rng.choice(started)
        with db_session() as db:
            try:
                PaymentService.cancel_paypal_payment(db, pg_order_id, fan.id)
            except CodedError:
                pass

    def webhook():
        event = rng.choice(["CHECKOUT.ORDER.APPROVED", "PAYMENT.CAPTURE.COMPLETED", "PAYMENT.CAPTURE.PENDING"])
        order = rng.choice(started)[0]
        if event == "CHECKOUT.ORDER.APPROVED" and paypal.orders[order]["status"] == "CREATED":
            return
        assert shop.webhook(event, order).status_code == 200

    def paypal_decides():
        for order_id, order in paypal.orders.items():
            if order["capture"] and order["capture"]["status"] == "PENDING":
                paypal.decide_held(order_id, rng.choice(["COMPLETED", "DECLINED"]))

    def job():
        run_job(datetime.now(timezone.utc) + timedelta(minutes=rng.choice([3, 90])))

    for _ in range(25):
        step = checkout if not started else rng.choice([checkout, checkout, capture, capture, capture, cancel, webhook, paypal_decides, job])
        steps.append(step.__name__)
        step()
        check_books(shop, paypal, settled=False)

    paypal_decides()
    while run_job(datetime.now(timezone.utc) + timedelta(minutes=3)):
        pass
    check_books(shop, paypal, settled=True)

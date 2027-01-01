import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.db.models.events import DirectSaleCampaign, Ticket, TicketType
from app.db.models.marketplace import Cart, Order, Payment, Product
from tests.integration.marketplace.test_paypal_capture_unavailable import (
    capture,
    client,
    new_pg_order_id,
    reload,
    shipping_status_of,
    start_order_checkout,
    start_ticket_checkout,
)

# ───────────────────────────────────────────────────────────────
# PayPal declining the capture (PaypalCaptureService.finalize), over
# real HTTP + Postgres. The fan approved on PayPal, we captured, and PayPal answered with the
# capture DECLINED: no money moved. The payment fails; a direct-sale ticket is cancelled and its
# seat stays free; an order is cancelled with its stock untouched and the cart kept, so the fan
# can try again. PayPal is never called: create_order and capture_order are patched.
#
# Only a declined capture *response* is covered here. PayPal can also refuse with an HTTP error
# (422 INSTRUMENT_DECLINED); that path escapes as a 500 today and belongs to bugs.md #8/#36.
# ───────────────────────────────────────────────────────────────

DECLINED = {"status": "COMPLETED", "purchase_units": [{"payments": {"captures": [{"id": "CAPTURE-D", "status": "DECLINED"}]}}]}


@pytest.fixture
def world(seed):
    """What the imported checkout helpers expect: an on-sale direct tier, a product, a fan."""
    concert = seed.concert(seed.company().id, seed.venue().id)
    direct = seed.ticket_type(concert.id, sale_method="direct")
    now = datetime.now(timezone.utc)
    seed.save(DirectSaleCampaign(ticket_type_id=direct.id, sale_start_at=now - timedelta(days=1), sale_end_at=now + timedelta(days=30)))
    return {"seed": seed, "direct": direct, "product": seed.product(seed.category().id, price=1000.0, quantity=10),
            "fan": seed.user("fan")}


def payment_of(seed, pg_order_id) -> Payment:
    seed.db.expire_all()
    return seed.db.query(Payment).filter(Payment.pg_order_id == pg_order_id).one()


def test_a_declined_ticket_capture_fails_the_payment_and_keeps_the_seat_free(world):
    seed, pg_order_id = world["seed"], new_pg_order_id()
    ticket_id = start_ticket_checkout(world, pg_order_id)

    res, paypal = capture(world, pg_order_id, DECLINED)

    assert res.status_code == 200
    assert (res.json()["status"], res.json()["is_paid"]) == ("failed", False)
    paypal.assert_called_once()
    assert paypal.call_args.args == (pg_order_id,)
    assert reload(seed, Ticket, ticket_id).status.value == "cancelled"
    assert reload(seed, TicketType, world["direct"].id).sold_quantity == 0
    assert payment_of(seed, pg_order_id).pg_payment_id is None  # nothing to refund
    # Resolved: a second capture (or the webhook) finds nothing pending and calls PayPal no more.
    again, paypal_again = capture(world, pg_order_id, DECLINED)
    assert again.status_code == 404
    paypal_again.assert_not_called()


def test_after_a_declined_ticket_the_fan_can_buy_again(world):
    seed = world["seed"]
    start_ticket_checkout(world, first := new_pg_order_id())
    capture(world, first, DECLINED)

    # The cancelled ticket isn't live, so the one-ticket-per-concert rule doesn't block a retry.
    retry_ticket = start_ticket_checkout(world, second := new_pg_order_id())
    res, _ = capture(world, second)

    assert res.json()["status"] == "success"
    assert reload(seed, Ticket, retry_ticket).status.value == "paid"
    assert reload(seed, TicketType, world["direct"].id).sold_quantity == 1


def test_a_declined_order_capture_cancels_the_order_and_keeps_stock_and_cart(world):
    seed, pg_order_id = world["seed"], new_pg_order_id()
    order_id = start_order_checkout(world, pg_order_id, units=2)

    res, paypal = capture(world, pg_order_id, DECLINED)

    assert res.status_code == 200
    assert res.json()["status"] == "failed"
    paypal.assert_called_once()
    assert paypal.call_args.args == (pg_order_id,)
    assert reload(seed, Order, order_id).status.value == "cancelled"
    assert shipping_status_of(seed, order_id) == "cancelled"
    assert reload(seed, Product, world["product"].id).quantity == 10
    seed.db.expire_all()
    cart = seed.db.query(Cart).filter(Cart.user_id == world["fan"].id).all()
    assert [(item.product_id, item.quantity) for item in cart] == [(world["product"].id, 2)]


def test_the_payment_status_route_reports_the_declined_order(world):
    seed, pg_order_id = world["seed"], new_pg_order_id()
    order_id = start_order_checkout(world, pg_order_id, units=1)
    capture(world, pg_order_id, DECLINED)

    res = client.get(f"/payment/status/order/{order_id}", headers=seed.headers(world["fan"]))
    assert res.status_code == 200
    assert (res.json()["status"], res.json()["payment_gateway"], res.json()["pg_order_id"]) == ("failed", "paypal", pg_order_id)
    assert uuid.UUID(res.json()["order_id"]) == order_id

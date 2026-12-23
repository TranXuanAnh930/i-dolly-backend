import uuid

import pytest
from fastapi.testclient import TestClient

from app.db.models.marketplace import Order, OrderItem, Payment
from main import app

# ───────────────────────────────────────────────────────────────
# Integer yen (plans/integer-yen.md): checkout taxes each line, and what managers see is summed from
# the same per-line amounts, so it equals what the fan was charged. Before line_total, 2 x ¥15 was
# charged ¥33 but listed as ¥34 (2 x with_tax(15)).
# ───────────────────────────────────────────────────────────────

client = TestClient(app)


@pytest.fixture
def world(seed):
    company = seed.company()
    product = seed.product(seed.category().id, price=15, quantity=50)
    seed.merch(product.id, idol_id=seed.idol(company.id).id)
    return {"seed": seed, "product": product, "fan": seed.user("fan"),
            "manager": seed.user("manager", company.id)}


def checkout(world, quantity, amount):
    seed, fan, product = world["seed"], world["fan"], world["product"]
    headers = seed.headers(fan)
    added = client.post("/cart/add_cart", json={"product_id": str(product.id), "quantity": quantity}, headers=headers)
    assert added.status_code == 200, added.json()
    return client.post("/order/checkout", headers=headers, json={
        "amount": amount, "shipping_address_id": str(seed.address(fan.id).id),
        "gateway": "mock", "simulate_succ": True, "idempotency_key": str(uuid.uuid4()),
    })


def test_what_managers_see_equals_what_the_fan_was_charged(world):
    seed, product = world["seed"], world["product"]
    placed = checkout(world, quantity=2, amount=33)  # with_tax(15 * 2)
    assert placed.status_code == 200, placed.json()
    order_id = placed.json()["id"]

    seed.db.expire_all()
    order = seed.db.get(Order, uuid.UUID(order_id))
    lines = seed.db.query(OrderItem).filter(OrderItem.order_id == order.id).all()
    payment = seed.db.query(Payment).filter(Payment.order_id == order.id).one()
    assert order.total_price == payment.amount == sum(line.line_total for line in lines) == 33
    assert lines[0].price == 17  # the taxed unit price, for display

    orders_page = client.get("/order/manager-orders-page", headers=seed.headers(world["manager"])).json()
    listed = next(o for o in orders_page["data"] if o["id"] == order_id)
    assert listed["company_total"] == 33

    sales = client.get(f"/products/{product.id}/sales", headers=seed.headers(world["manager"])).json()
    assert sales["data"][0]["line_total"] == 33

    fan_view = client.get(f"/order/single_placed_order/{order_id}", headers=seed.headers(world["fan"])).json()
    assert fan_view["total_price"] == fan_view["items"][0]["line_total"] == 33


def test_amounts_come_back_as_json_integers(world):
    placed = checkout(world, quantity=1, amount=17)
    assert placed.status_code == 200, placed.json()
    body = placed.json()
    assert type(body["total_price"]) is int
    assert type(body["items"][0]["price"]) is int


def test_a_fractional_price_is_rejected_at_the_api(world):
    seed = world["seed"]
    admin = seed.user("admin")
    res = client.put(f"/products/update/{world['product'].id}", headers=seed.headers(admin), json={
        "name": "p", "price": 15.5, "description": "d", "quantity": 1,
        "category_id": str(world["product"].category_id),
    })
    assert res.status_code == 422

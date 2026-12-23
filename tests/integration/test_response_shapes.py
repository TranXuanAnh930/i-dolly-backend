import pytest
from fastapi.testclient import TestClient

from main import app

# ───────────────────────────────────────────────────────────────
# The exact fields of the responses that used to be raw rows or hand-built JSON: declaring a model
# for them must not drop a field a client gets.
# ───────────────────────────────────────────────────────────────

client = TestClient(app)


@pytest.fixture
def fan(seed):
    return seed.user("fan")


def test_add_to_cart_returns_the_cart_row(seed, fan):
    product = seed.product(seed.category().id, price=1500)

    res = client.post("/cart/add_cart", json={"product_id": str(product.id), "quantity": 2}, headers=seed.headers(fan))

    assert res.status_code == 200
    row = res.json()
    assert row.pop("id")
    assert row == {"user_id": str(fan.id), "product_id": str(product.id), "quantity": 2, "price": 1500, "total_price": 3000}


def test_shipping_status_routes_return_the_whole_row(seed, fan):
    order = seed.order(fan.id, [(seed.product(seed.category().id), 1)])

    read = client.get(f"/order/shipping_status/{order.id}", headers=seed.headers(fan))
    updated = client.patch(f"/order/update_shipping_status/{order.id}", params={"new_status": "shipped"},
                           headers=seed.headers(seed.user("admin")))

    for res, status in ((read, "pending"), (updated, "shipped")):
        assert res.status_code == 200
        assert set(res.json()) == {"id", "order_id", "status", "updated_at"}
        assert (res.json()["order_id"], res.json()["status"]) == (str(order.id), status)


def test_session_routes_return_the_access_token_and_never_the_refresh_token(seed, fan):
    login = client.post("/account/login", data={"username": fan.email, "password": "password123"})
    assert login.status_code == 200
    assert set(login.json()) == {"access_token"}

    refreshed = client.post("/account/refresh", cookies={"refresh_token": login.cookies.get("refresh_token")})
    changed = client.put("/profile/change-password", json={"old_password": "password123", "new_password": "newpassword456"},
                         headers=seed.headers(fan))
    for res in (refreshed, changed):
        assert res.status_code == 200, res.json()
        assert set(res.json()) == {"msg", "access_token"}
        assert res.cookies.get("refresh_token")

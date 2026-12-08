import pytest
from fastapi.testclient import TestClient

from app.db.models.talent import ManagementCompany
from main import app

# ───────────────────────────────────────────────────────────────
# Accounts that lost their standing (plans/rbac-redesign.md, phase 0):
# - bugs.md #39: a manager whose company is gone is refused with 403 no_company, instead of their
#   company_id None being read as "every company" by the manager pages.
# - bugs.md #42: a deactivated account can't use a token, log in or refresh.
# ───────────────────────────────────────────────────────────────

client = TestClient(app)

MANAGER_PAGES = [
    "/order/manager-orders-page",
    "/products/manager-products-page",
    "/products/manager-product-form-page",
    "/idols/manager-idols-page",
    "/groups/manager-groups-page",
    "/concerts/manager-events-page",
]


@pytest.fixture
def two_companies(seed):
    """Company A's manager; company B's album, bought by a fan."""
    a, b = seed.company(), seed.company()
    manager = seed.user("manager", company_id=a.id)
    product_b = seed.product(seed.category().id, name="company-b-album")
    seed.album(product_b.id, idol_id=seed.idol(b.id).id)
    seed.order(seed.user("fan").id, [(product_b, 1)])
    return {"seed": seed, "a": a, "manager": manager}


def delete_company(seed, company_id):
    seed.db.delete(seed.db.get(ManagementCompany, company_id))
    seed.db.commit()


@pytest.mark.parametrize("path", MANAGER_PAGES)
def test_a_manager_with_a_company_still_gets_the_manager_pages(two_companies, path):
    res = client.get(path, headers=two_companies["seed"].headers(two_companies["manager"]))
    assert res.status_code == 200, res.json()
    assert "company-b-album" not in res.text


@pytest.mark.parametrize("path", MANAGER_PAGES)
def test_a_manager_whose_company_was_deleted_is_refused(two_companies, path):
    seed = two_companies["seed"]
    delete_company(seed, two_companies["a"].id)

    res = client.get(path, headers=seed.headers(two_companies["manager"]))

    assert res.status_code == 403
    assert res.json()["code"] == "no_company"
    assert "company-b-album" not in res.text


def test_a_manager_without_a_company_cannot_write_either(seed):
    manager = seed.user("manager")

    res = client.post("/groups/add", json={"name": "x", "company_id": str(seed.company().id)},
                      headers=seed.headers(manager))

    assert res.status_code == 403
    assert res.json()["code"] == "no_company"


def test_an_admin_is_not_affected(seed):
    assert client.get("/order/manager-orders-page", headers=seed.headers(seed.user("admin"))).status_code == 200


# ─── deactivated accounts ──────────────────────────────────────

def deactivate(seed, user):
    user.is_active = False
    seed.db.commit()


def login(user):
    return client.post("/account/login", data={"username": user.email, "password": "password123"})


def test_a_deactivated_account_cannot_use_its_token(seed):
    fan = seed.user("fan")
    headers = seed.headers(fan)
    assert client.get("/profile/me", headers=headers).status_code == 200

    deactivate(seed, fan)

    assert client.get("/profile/me", headers=headers).status_code == 401


def test_a_deactivated_account_cannot_log_in(seed):
    fan = seed.user("fan")
    deactivate(seed, fan)

    res = login(fan)

    # Same answer as a wrong password: login doesn't reveal that the account exists.
    assert res.status_code == 401
    assert res.json()["code"] == "invalid_credentials"


def test_a_deactivated_account_cannot_refresh(seed):
    fan = seed.user("fan")
    res = login(fan)
    assert res.status_code == 200, res.json()
    cookie = res.cookies.get("refresh_token")  # secure=True: passed explicitly, as elsewhere

    deactivate(seed, fan)

    assert client.post("/account/refresh", cookies={"refresh_token": cookie}).status_code == 401


def test_a_deactivated_manager_is_refused_before_any_role_check(seed):
    manager = seed.user("manager", company_id=seed.company().id)
    deactivate(seed, manager)

    assert client.get("/order/manager-orders-page", headers=seed.headers(manager)).status_code == 401

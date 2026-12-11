import pytest
from fastapi.testclient import TestClient

from app.authz import Permission
from main import app

# ───────────────────────────────────────────────────────────────
# What the API tells the frontend about access (plans/rbac-redesign.md §3.9, phase 5):
# /profile/me carries the account's company and the permissions it holds, and a 403 for a
# missing permission names it, whether the route gate or a service refused.
# ───────────────────────────────────────────────────────────────

client = TestClient(app)

EDITOR = ["console.read", "buyer.read", "talent.manage", "event.manage", "lottery.draw", "product.manage",
          "order.fulfil", "lookup.manage"]


@pytest.fixture
def world(seed):
    company = seed.company()
    return {"seed": seed, "company": company}


def me(seed, user):
    res = client.get("/profile/me", headers=seed.headers(user))
    assert res.status_code == 200
    return res.json()


def staff(world, company_role):
    return world["seed"].user("manager", company_id=world["company"].id, company_role=company_role)


# ─── /profile/me ───────────────────────────────────────────────

def test_an_owner_sees_their_company_and_every_company_permission(world):
    body = me(world["seed"], staff(world, "owner"))
    company = world["company"]
    assert body["company"] == {"id": str(company.id), "name": company.name, "role": "owner", "is_active": True}
    assert body["permissions"] == ["console.read", "buyer.read", "talent.manage", "event.manage", "lottery.draw",
                                   "product.manage", "order.fulfil", "members.manage", "audit.read", "lookup.manage"]
    # The fields the frontend reads today stay.
    assert (body["role"], body["company_id"], body["company_role"]) == ("manager", str(company.id), "owner")


def test_an_editor_and_a_viewer(world):
    assert me(world["seed"], staff(world, "editor"))["permissions"] == EDITOR
    viewer = me(world["seed"], staff(world, "viewer"))
    assert (viewer["company"]["role"], viewer["permissions"]) == ("viewer", ["console.read"])


def test_a_deactivated_companys_manager_holds_nothing(world):
    seed = world["seed"]
    user = staff(world, "owner")
    world["company"].is_active = False
    seed.db.commit()
    body = me(seed, user)
    assert body["company"]["is_active"] is False
    assert body["permissions"] == []


def test_an_admin_holds_every_permission_and_has_no_company(seed):
    body = me(seed, seed.user("admin"))
    assert body["company"] is None
    assert body["permissions"] == [permission.value for permission in Permission]


def test_a_fan_holds_none(seed):
    body = me(seed, seed.user("fan"))
    assert (body["company"], body["permissions"]) == (None, [])


# ─── 403 bodies ────────────────────────────────────────────────

def refused(res, code="forbidden"):
    assert res.status_code == 403
    assert res.json()["code"] == code
    return res.json()


def test_the_gate_names_the_permission_a_role_lacks(world):
    viewer = world["seed"].headers(staff(world, "viewer"))
    body = refused(client.post("/groups/add", json={"name": "g", "company_id": str(world["company"].id)}, headers=viewer))
    assert body["permission"] == "talent.manage"


def test_the_gate_names_it_for_a_fan_and_for_an_admin_route(world):
    seed = world["seed"]
    fan = seed.headers(seed.user("fan"))
    assert refused(client.get("/idols/manager-idols-page", headers=fan))["permission"] == "console.read"
    editor = seed.headers(staff(world, "editor"))
    assert refused(client.post("/categories/add", json={"name": "c"}, headers=editor))["permission"] == "platform.catalog"


def test_another_companys_resource_is_refused_as_other_company_naming_no_permission(world):
    seed = world["seed"]
    theirs = seed.group(seed.company().id)
    editor = seed.headers(staff(world, "editor"))
    body = refused(client.put(f"/groups/update/{theirs.id}", json={"name": "taken over"}, headers=editor), code="other_company")
    assert "permission" not in body


def test_other_refusals_carry_their_code_and_no_permission(world):
    seed = world["seed"]
    orphan = seed.headers(seed.user("manager"))
    body = refused(client.get("/idols/manager-idols-page", headers=orphan), code="no_company")
    assert "permission" not in body

    product = seed.product(seed.category().id)
    editor = seed.headers(staff(world, "editor"))
    body = refused(client.post("/cart/add_cart", json={"product_id": str(product.id), "quantity": 1}, headers=editor),
                   code="fan_only_purchase")
    assert "permission" not in body

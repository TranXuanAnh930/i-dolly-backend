import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.db.models.events import Concert
from app.db.models.identity import Users
from app.db.models.talent import Group, ManagementCompany
from main import app
from tests.integration._concurrency import db_session

# ───────────────────────────────────────────────────────────────
# Company roles and company deactivation (plans/rbac-redesign.md, phase 2): what an owner,
# editor and viewer stored in users.company_role may do, the constraints that keep company and
# role together, the RESTRICT foreign keys, and a deactivated company's staff being refused.
# ───────────────────────────────────────────────────────────────

client = TestClient(app)


@pytest.fixture
def company(seed):
    company = seed.company()
    concert = seed.concert(company.id, seed.venue().id)
    return {"seed": seed, "company": company, "concert": concert, "admin": seed.user("admin")}


def staff(world, company_role):
    seed = world["seed"]
    return seed.headers(seed.user("manager", company_id=world["company"].id, company_role=company_role))


def add_group(world, headers):
    return client.post("/groups/add", json={"name": f"g-{uuid.uuid4()}", "company_id": str(world["company"].id)}, headers=headers)


# ─── what each stored role may do ──────────────────────────────

@pytest.mark.parametrize("path", [
    "/idols/manager-idols-page",
    "/groups/manager-groups-page",
    "/concerts/manager-events-page",
    "/products/manager-products-page",
])
def test_a_viewer_reads_the_console(company, path):
    assert client.get(path, headers=staff(company, "viewer")).status_code == 200


def test_a_viewer_reads_sales_numbers(company):
    res = client.get(f"/tickets/concert/{company['concert'].id}/sales", headers=staff(company, "viewer"))
    assert res.status_code == 200


@pytest.mark.parametrize("path", [
    "/order/manager-orders-page",                       # buyer names and emails
    "/lottery_entries/concert/{concert}/results",       # entrant emails
])
def test_a_viewer_never_sees_a_buyer(company, path):
    res = client.get(path.format(concert=company["concert"].id), headers=staff(company, "viewer"))
    assert res.status_code == 403
    assert res.json()["code"] == "forbidden"


def test_a_viewer_cannot_change_anything(company):
    assert add_group(company, staff(company, "viewer")).status_code == 403


@pytest.mark.parametrize("company_role", ["owner", "editor"])
def test_owners_and_editors_manage_their_company(company, company_role):
    res = add_group(company, staff(company, company_role))
    assert res.status_code == 200, res.json()
    company["seed"].track(Group, uuid.UUID(res.json()["id"]))


# ─── create-manager and /profile/me ────────────────────────────

def create_manager(world, **extra):
    body = {"name": "New", "email": f"new-{uuid.uuid4()}@example.com", "password": "pass1234",
            "company_id": str(world["company"].id), **extra}
    res = client.post("/profile/create-manager", json=body, headers=world["seed"].headers(world["admin"]))
    assert res.status_code == 200, res.json()
    world["seed"].track(Users, uuid.UUID(res.json()["id"]))
    return res.json()


def test_a_new_manager_is_an_editor_unless_the_admin_picks_a_role(company):
    assert create_manager(company)["company_role"] == "editor"
    assert create_manager(company, company_role="viewer")["company_role"] == "viewer"
    assert create_manager(company, company_role="owner")["company_role"] == "owner"


def test_profile_me_shows_the_company_role(company):
    me = client.get("/profile/me", headers=staff(company, "viewer")).json()
    assert (me["company_id"], me["company_role"]) == (str(company["company"].id), "viewer")


# ─── the database keeps company and role together ──────────────

@pytest.mark.parametrize("role, company_role, with_company", [
    ("manager", None, True),       # a company without a role
    ("manager", "editor", False),  # a role without a company
    ("fan", "viewer", True),       # a role on someone who isn't a manager
    ("admin", "owner", True),
])
def test_the_database_refuses_a_company_and_role_that_dont_go_together(company, role, company_role, with_company):
    with db_session() as db:
        db.add(Users(name="x", email=f"x-{uuid.uuid4()}@example.com", hashed_password="x", role=role,
                     company_id=company["company"].id if with_company else None, company_role=company_role))
        with pytest.raises(IntegrityError, match="ck_users_company"):
            db.commit()


def test_a_company_with_a_concert_cant_be_deleted_even_bypassing_the_service(company):
    # The service refuses first (409); this is the database backstop: no cascade to the concert.
    with db_session() as db:
        with pytest.raises(IntegrityError, match="concerts_company_id_fkey"):
            db.execute(text("DELETE FROM management_companies WHERE id = :id"), {"id": company["company"].id})
            db.commit()
    with db_session() as db:
        assert db.get(Concert, company["concert"].id) is not None


def test_a_company_with_a_manager_cant_be_deleted_even_bypassing_the_service(seed):
    company = seed.company()
    seed.user("manager", company_id=company.id)
    with db_session() as db:
        with pytest.raises(IntegrityError, match="fk_users_company"):
            db.execute(text("DELETE FROM management_companies WHERE id = :id"), {"id": company.id})
            db.commit()


# ─── deactivating a company ────────────────────────────────────

def set_active(world, active, headers=None):
    action = "activate" if active else "deactivate"
    headers = headers or world["seed"].headers(world["admin"])
    return client.patch(f"/management_companies/{action}/{world['company'].id}", headers=headers)


def test_a_deactivated_companys_staff_are_refused_until_it_is_reactivated(company):
    owner = staff(company, "owner")
    assert client.get("/idols/manager-idols-page", headers=owner).status_code == 200

    res = set_active(company, False)
    assert res.status_code == 200 and res.json()["is_active"] is False

    for res in (client.get("/idols/manager-idols-page", headers=owner), add_group(company, owner)):
        assert res.status_code == 403
        assert res.json()["code"] == "company_inactive"

    assert set_active(company, True).json()["is_active"] is True
    assert client.get("/idols/manager-idols-page", headers=owner).status_code == 200


def test_deactivating_leaves_admins_and_the_public_pages_alone(company):
    set_active(company, False)
    seed = company["seed"]

    assert client.get("/concerts/manager-events-page", headers=seed.headers(company["admin"])).status_code == 200
    listed = {c["id"]: c for c in client.get("/management_companies/all").json()}
    assert listed[str(company["company"].id)]["is_active"] is False
    assert client.get(f"/concerts/{company['concert'].id}/detail").status_code == 200


def test_only_an_admin_deactivates_a_company(company):
    assert set_active(company, False, headers=staff(company, "owner")).status_code == 403
    assert client.patch(f"/management_companies/deactivate/{uuid.uuid4()}",
                        headers=company["seed"].headers(company["admin"])).status_code == 404
    with db_session() as db:
        assert db.get(ManagementCompany, company["company"].id).is_active is True

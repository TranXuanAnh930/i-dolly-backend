import threading
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import IntegrityError

from app.db.models.events import Ticket
from app.db.models.identity import Users
from app.db.models.marketplace import Payment
from app.db.models.talent import ManagementCompany
from main import app
from tests.integration._concurrency import db_session

# ───────────────────────────────────────────────────────────────
# bugs.md #40: deleting a company with concerts, idols or groups answered 500 (the ORM tried to
# null their NOT NULL company_id), and one with only managers succeeded and left them without a
# company (#39). Only an empty company may be deleted now, and the rest get a 409
# (plans/rbac-redesign.md, 0.3).
# ───────────────────────────────────────────────────────────────

client = TestClient(app)


@pytest.fixture
def admin_headers(seed):
    return seed.headers(seed.user("admin"))


def delete(company_id, headers):
    return client.delete(f"/management_companies/delete/{company_id}", headers=headers)


def still_there(seed, company_id):
    seed.db.expire_all()
    return seed.db.get(ManagementCompany, company_id) is not None


def test_a_company_with_a_paid_ticket_is_not_deleted(seed, admin_headers):
    company = seed.company()
    tier = seed.ticket_type(seed.concert(company.id, seed.venue().id).id)
    fan = seed.user("fan")
    ticket = seed.save(Ticket(ticket_type_id=tier.id, user_id=fan.id, status="paid"))
    payment = seed.save(Payment(user_id=fan.id, ticket_id=ticket.id, amount=110, status="success",
                                is_paid=True, idempotency_key=uuid.uuid4()))

    res = delete(company.id, admin_headers)

    assert res.status_code == 409
    assert res.json()["code"] == "company_not_empty"
    seed.db.expire_all()
    assert seed.db.get(Ticket, ticket.id) is not None
    assert seed.db.get(Payment, payment.id) is not None


def test_a_company_with_a_manager_is_not_deleted(seed, admin_headers):
    company = seed.company()
    seed.user("manager", company_id=company.id)

    assert delete(company.id, admin_headers).status_code == 409
    assert still_there(seed, company.id)


@pytest.mark.parametrize("talent", ["idol", "group"])
def test_a_company_with_talent_is_not_deleted(seed, admin_headers, talent):
    company = seed.company()
    product = seed.product(seed.category().id)
    if talent == "idol":
        seed.album(product.id, idol_id=seed.idol(company.id).id)
    else:
        seed.group(company.id)

    res = delete(company.id, admin_headers)

    assert res.status_code == 409
    assert res.json()["code"] == "company_not_empty"
    assert still_there(seed, company.id)


def test_an_empty_company_is_deleted(seed, admin_headers):
    company = seed.company()

    assert delete(company.id, admin_headers).status_code == 200
    assert not still_there(seed, company.id)


def test_promoting_a_manager_clears_their_company_and_frees_it_for_deletion(seed, admin_headers):
    company = seed.company()
    manager = seed.user("manager", company_id=company.id)

    assert client.post("/profile/make-admin", json={"user_id": str(manager.id)}, headers=admin_headers).status_code == 200
    seed.db.expire_all()
    promoted = seed.db.get(Users, manager.id)
    assert (promoted.role.value, promoted.company_id, promoted.company_role) == ("admin", None, None)

    assert delete(company.id, admin_headers).status_code == 200


def test_an_admin_can_no_longer_carry_a_company(seed):
    # The state that used to block deletion (a promoted admin keeping company_id) is refused by
    # the database now; the backfill migration cleared the existing ones.
    with pytest.raises(IntegrityError, match="ck_users_company"):
        seed.user("admin", company_id=seed.company().id)
    seed.db.rollback()


def test_a_manager_added_while_the_delete_runs_is_seen(seed, admin_headers):
    # The delete locks the company row before checking it, so a manager inserted by a concurrent
    # transaction makes it wait, then refuse, instead of deleting the company under the manager.
    company = seed.company()
    outcome = {}
    worker = threading.Thread(target=lambda: outcome.update(res=delete(company.id, admin_headers)))
    with db_session() as other:
        manager = Users(name="late", email=f"late-{uuid.uuid4()}@example.com", hashed_password="x",
                        role="manager", company_id=company.id, company_role="editor", is_verified=True)
        other.add(manager)
        other.flush()  # the foreign key check holds a lock on the company row until commit
        worker.start()
        worker.join(timeout=1.0)
        assert worker.is_alive(), "the delete should wait for the uncommitted manager"
        other.commit()
        seed.track(Users, manager.id)
    worker.join(timeout=10)

    assert outcome["res"].status_code == 409
    assert outcome["res"].json()["code"] == "company_not_empty"
    assert still_there(seed, company.id)

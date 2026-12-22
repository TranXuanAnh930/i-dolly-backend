import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.db.models.events import LotteryCampaign, Ticket
from app.db.models.identity import Users
from app.db.models.shared import AuditEvent
from app.db.models.talent import ManagementCompany
from app.services.events.lottery_draw_service import LotteryDrawService
from tests.integration._concurrency import db_session
from tests.integration.events.test_lottery_concurrency import build_drawable_concert, cleanup_concert_scenario
from tests.integration.identity._team import accept, client, invite, new_email, resend

# ───────────────────────────────────────────────────────────────
# The audit log (plans/rbac-redesign.md §3.8, phase 4): each authorization-relevant change writes
# one event with who, what, which company and the changed fields, in the same transaction, so a
# refused change writes nothing. Admins read every event; owners read their own company's.
# ───────────────────────────────────────────────────────────────

MEMBERS = "/companies/me/members"


@pytest.fixture
def world(seed):
    company = seed.company()
    owner = seed.user("manager", company_id=company.id, company_role="owner")
    editor = seed.user("manager", company_id=company.id, company_role="editor")
    admin = seed.user("admin")
    return {"seed": seed, "company": company, "owner": owner, "editor": editor, "admin": admin,
            "owner_h": seed.headers(owner), "admin_h": seed.headers(admin)}


def events_for(seed, target_id) -> list[AuditEvent]:
    seed.db.expire_all()
    return (seed.db.query(AuditEvent).filter(AuditEvent.target_id == uuid.UUID(str(target_id)))
            .order_by(AuditEvent.occurred_at, AuditEvent.seq).all())


def only_event(seed, target_id) -> AuditEvent:
    event, = events_for(seed, target_id)
    return event


def change(before, after) -> dict:
    return {"before": before, "after": after}


# ─── invitations and members ───────────────────────────────────

def test_an_invitation_sent_and_accepted(world):
    seed, company = world["seed"], world["company"]
    email = new_email()
    sent = invite(world["owner_h"], email, "viewer")
    invitation_id = sent.response.json()["id"]
    user_id = accept(seed, sent.token).json()["id"]

    sent_event, accepted = events_for(seed, invitation_id)
    assert (sent_event.action, sent_event.actor_id, sent_event.company_id) == ("invitation.sent", world["owner"].id, company.id)
    assert sent_event.target_type == "invitation"
    assert sent_event.changes == {"email": change(None, email), "company_role": change(None, "viewer")}
    # The account an invitation creates is the actor of its acceptance.
    assert (accepted.action, str(accepted.actor_id)) == ("invitation.accepted", user_id)
    assert accepted.changes == {"status": change("pending", "accepted")}


def test_an_invitation_resent_and_revoked(world):
    seed = world["seed"]
    first = invite(world["owner_h"], new_email()).response.json()["id"]
    second = resend(world["owner_h"], first).response.json()["id"]
    client.delete(f"/companies/me/invitations/{second}", headers=world["owner_h"])

    resent, revoked = events_for(seed, second)
    assert resent.action == "invitation.resent"
    assert resent.changes == {"invitation_id": change(first, second)}
    assert (revoked.action, revoked.changes) == ("invitation.revoked", {"status": change("pending", "revoked")})


def test_a_member_role_change_and_removal(world):
    seed, editor = world["seed"], world["editor"]
    client.patch(f"{MEMBERS}/{editor.id}", json={"company_role": "viewer"}, headers=world["owner_h"])
    client.delete(f"{MEMBERS}/{editor.id}", headers=world["owner_h"])

    changed, removed = events_for(seed, editor.id)
    assert (changed.action, changed.actor_id, changed.company_id) == ("member.role_changed", world["owner"].id, world["company"].id)
    assert changed.changes == {"company_role": change("editor", "viewer")}
    assert (removed.action, removed.changes) == ("member.removed", {"is_active": change(True, False)})


def test_an_unchanged_role_writes_nothing(world):
    client.patch(f"{MEMBERS}/{world['editor'].id}", json={"company_role": "editor"}, headers=world["owner_h"])
    assert events_for(world["seed"], world["editor"].id) == []


def test_a_refused_change_writes_nothing(world):
    seed, owner = world["seed"], world["owner"]
    res = client.patch(f"{MEMBERS}/{owner.id}", json={"company_role": "editor"}, headers=world["owner_h"])
    assert res.status_code == 409
    res = client.post("/profile/make-admin", json={"user_id": str(owner.id)}, headers=world["admin_h"])
    assert res.status_code == 409
    assert events_for(seed, owner.id) == []


# ─── accounts (admin) ──────────────────────────────────────────

def test_an_admin_patch_writes_one_event_per_kind_of_change(world):
    seed, editor = world["seed"], world["editor"]
    client.patch(f"/admin/users/{editor.id}", json={"is_active": False, "company_role": "owner"}, headers=world["admin_h"])
    client.patch(f"/admin/users/{editor.id}", json={"is_active": True, "role": "admin"}, headers=world["admin_h"])

    deactivated, owner_named, reactivated, promoted = events_for(seed, editor.id)
    assert (deactivated.action, deactivated.actor_id) == ("user.deactivated", world["admin"].id)
    assert (owner_named.action, owner_named.changes) == ("member.role_changed", {"company_role": change("editor", "owner")})
    assert reactivated.action == "user.reactivated"
    assert promoted.action == "user.role_changed"
    assert promoted.changes == {"role": change("manager", "admin"), "company_id": change(str(world["company"].id), None),
                                "company_role": change("owner", None)}
    # Filed under the company the user was on, so its owners see them leave.
    assert {e.company_id for e in (deactivated, owner_named, reactivated, promoted)} == {world["company"].id}


def test_the_deprecated_routes_are_recorded(world):
    seed = world["seed"]
    res = client.post("/profile/create-manager", headers=world["admin_h"], json={
        "name": "M", "email": new_email(), "password": "secret123", "company_id": str(world["company"].id),
        "company_role": "viewer"})
    seed.track(Users, uuid.UUID(res.json()["id"]))
    created = only_event(seed, res.json()["id"])
    assert (created.action, created.changes["company_role"]) == ("user.created", change(None, "viewer"))

    client.post("/profile/make-admin", json={"user_id": str(world["editor"].id)}, headers=world["admin_h"])
    promoted = only_event(seed, world["editor"].id)
    assert (promoted.action, promoted.company_id) == ("user.role_changed", world["company"].id)
    assert promoted.changes == {"role": change("manager", "admin"), "company_id": change(str(world["company"].id), None),
                                "company_role": change("editor", None)}


def test_staff_deleting_their_account_is_recorded_and_a_fan_is_not(world):
    seed, editor_id = world["seed"], world["editor"].id
    fan = seed.user("fan")
    fan_id = fan.id
    client.delete("/profile/delete", headers=seed.headers(world["editor"]))
    client.delete("/profile/delete", headers=seed.headers(fan))

    deleted = only_event(seed, editor_id)
    assert (deleted.action, deleted.actor_id, deleted.company_id) == ("user.deleted", editor_id, world["company"].id)
    assert deleted.changes == {"role": change("manager", None), "company_role": change("editor", None)}
    assert events_for(seed, fan_id) == []


# ─── companies ─────────────────────────────────────────────────

def test_a_company_lifecycle(world):
    seed, admin_h = world["seed"], world["admin_h"]
    res = client.post("/management_companies/add", json={"name": "Audit Co"}, headers=admin_h)
    company_id = res.json()["id"]
    seed.track(ManagementCompany, uuid.UUID(company_id))
    client.put(f"/management_companies/update/{company_id}", json={"name": "Audit Co 2"}, headers=admin_h)
    client.put(f"/management_companies/update/{company_id}", json={"name": "Audit Co 2"}, headers=admin_h)  # no change
    client.patch(f"/management_companies/deactivate/{company_id}", headers=admin_h)
    client.patch(f"/management_companies/deactivate/{company_id}", headers=admin_h)  # already
    client.patch(f"/management_companies/activate/{company_id}", headers=admin_h)
    client.delete(f"/management_companies/delete/{company_id}", headers=admin_h)

    events = events_for(seed, company_id)
    assert [e.action for e in events] == ["company.created", "company.updated", "company.deactivated",
                                          "company.reactivated", "company.deleted"]
    assert events[1].changes == {"name": change("Audit Co", "Audit Co 2")}
    assert events[-1].changes == {"name": change("Audit Co 2", None)}
    assert {str(e.company_id) for e in events} == {company_id}


def test_a_refused_company_delete_writes_nothing(world):
    res = client.delete(f"/management_companies/delete/{world['company'].id}", headers=world["admin_h"])
    assert res.status_code == 409
    assert events_for(world["seed"], world["company"].id) == []


# ─── money and tickets ─────────────────────────────────────────

def test_a_ticket_price_change(world):
    seed, company = world["seed"], world["company"]
    tier = seed.ticket_type(seed.concert(company.id, seed.venue().id).id, price=100.0)

    res = client.put(f"/ticket_types/update/{tier.id}", json={"price": 150.0}, headers=seed.headers(world["editor"]))
    assert res.status_code == 403  # managers can't change a price: nothing written
    client.put(f"/ticket_types/update/{tier.id}", json={"price": 150.0}, headers=world["admin_h"])
    client.put(f"/ticket_types/update/{tier.id}", json={"price": 150.0}, headers=world["admin_h"])  # no change

    changed = only_event(seed, tier.id)
    assert (changed.action, changed.company_id, changed.target_type) == ("ticket_type.price_changed", company.id, "ticket_type")
    assert changed.changes == {"price": change(100.0, 150.0)}


def test_the_lottery_draw(world):
    admin, company, venue, concert, tier, campaign, fan_ids = build_drawable_concert(total_quantity=1, entrant_count=2)
    try:
        with db_session() as db:
            db.get(LotteryCampaign, campaign.id).entry_end_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()
        with db_session() as db:
            LotteryDrawService.draw_lottery(db, admin, concert.id)

        drawn = only_event(world["seed"], concert.id)
        assert (drawn.action, drawn.actor_id, drawn.company_id, drawn.target_type) == ("lottery.drawn", admin.id, company.id, "concert")
        assert drawn.changes == {"status": change("open", "drawn"), "entries": change(None, 2), "winners": change(None, 1)}
    finally:
        cleanup_concert_scenario(company.id, venue.id, fan_ids + [admin.id])


def test_a_shipping_status_override_is_platform_wide(world):
    seed = world["seed"]
    product = seed.product(seed.category().id)
    order = seed.order(seed.user("fan").id, [(product, 1)])
    client.patch(f"/order/update_shipping_status/{order.id}", params={"new_status": "shipped"}, headers=world["admin_h"])

    overridden = only_event(seed, order.id)
    assert (overridden.action, overridden.company_id) == ("order.status_overridden", None)
    assert overridden.changes == {"shipping_status": change("pending", "shipped")}


def test_admin_ticket_crud(world):
    seed, company = world["seed"], world["company"]
    tier = seed.ticket_type(seed.concert(company.id, seed.venue().id).id)
    fan = seed.user("fan")
    ticket_id = client.post("/tickets/add", json={"ticket_type_id": str(tier.id), "user_id": str(fan.id)},
                            headers=world["admin_h"]).json()["id"]
    seed.track(Ticket, uuid.UUID(ticket_id))
    client.put(f"/tickets/update/{ticket_id}", json={"issued_code": "ABC-1"}, headers=world["admin_h"])
    client.delete(f"/tickets/delete/{ticket_id}", headers=world["admin_h"])

    created, updated, deleted = events_for(seed, ticket_id)
    assert [e.action for e in (created, updated, deleted)] == ["ticket.created", "ticket.updated", "ticket.deleted"]
    assert {e.company_id for e in (created, updated, deleted)} == {company.id}
    assert created.changes == {"ticket_type_id": change(None, str(tier.id)), "user_id": change(None, str(fan.id))}
    assert updated.changes == {"issued_code": change(None, "ABC-1")}
    assert deleted.changes["user_id"] == change(str(fan.id), None)


# ─── reading the log ───────────────────────────────────────────

def test_an_owner_reads_their_companys_log_only(world):
    seed = world["seed"]
    other = seed.company()
    other_owner = seed.user("manager", company_id=other.id, company_role="owner")
    invite(seed.headers(other_owner), new_email())                           # another company
    invite(world["owner_h"], new_email())                                    # theirs, by them
    client.patch(f"/admin/users/{world['editor'].id}", json={"company_role": "viewer"}, headers=world["admin_h"])  # theirs, by an admin

    res = client.get("/companies/me/audit", headers=world["owner_h"])
    assert res.status_code == 200
    body = res.json()
    assert body["count"] == 2
    assert [e["action"] for e in body["data"]] == ["member.role_changed", "invitation.sent"]  # newest first
    assert {e["company_id"] for e in body["data"]} == {str(world["company"].id)}
    assert body["data"][0]["actor_name"] == world["admin"].name


@pytest.mark.parametrize("company_role", ["editor", "viewer"])
def test_only_an_owner_reads_the_company_log(world, company_role):
    seed = world["seed"]
    staff = seed.user("manager", company_id=world["company"].id, company_role=company_role)
    assert client.get("/companies/me/audit", headers=seed.headers(staff)).status_code == 403


def test_an_admin_reads_the_whole_log_from_admin_audit(world):
    seed = world["seed"]
    res = client.get("/companies/me/audit", headers=world["admin_h"])
    assert (res.status_code, res.json()["code"]) == (403, "no_company")
    assert client.get("/admin/audit", headers=world["owner_h"]).status_code == 403

    product = seed.product(seed.category().id)
    order = seed.order(seed.user("fan").id, [(product, 1)])
    client.patch(f"/order/update_shipping_status/{order.id}", params={"new_status": "shipped"}, headers=world["admin_h"])
    res = client.get("/admin/audit", params={"target_id": str(order.id)}, headers=world["admin_h"])
    assert [e["action"] for e in res.json()["data"]] == ["order.status_overridden"]  # platform-wide, admins only


def test_the_log_filters_and_pages(world):
    editor = world["editor"]
    for role in ("viewer", "editor", "viewer"):
        client.patch(f"{MEMBERS}/{editor.id}", json={"company_role": role}, headers=world["owner_h"])
    invite(world["owner_h"], new_email())

    def get(path, headers, **params):
        return client.get(path, params=params, headers=headers).json()

    company = str(world["company"].id)
    assert get("/admin/audit", world["admin_h"], company_id=company)["count"] == 4
    assert get("/admin/audit", world["admin_h"], company_id=company, action="member.role_changed")["count"] == 3
    assert get("/companies/me/audit", world["owner_h"], target_type="invitation")["count"] == 1
    assert get("/companies/me/audit", world["owner_h"], target_id=str(editor.id))["count"] == 3
    assert get("/companies/me/audit", world["owner_h"], actor_id=str(world["admin"].id))["count"] == 0

    first = get("/companies/me/audit", world["owner_h"], limit=3, page=1)
    second = get("/companies/me/audit", world["owner_h"], limit=3, page=2)
    assert (first["count"], len(first["data"]), len(second["data"])) == (4, 3, 1)
    assert client.get("/admin/audit", params={"action": "made.up"}, headers=world["admin_h"]).status_code == 422


def test_a_deleted_actor_has_no_name(world):
    seed, editor_id = world["seed"], world["editor"].id
    client.delete("/profile/delete", headers=seed.headers(world["editor"]))
    event, = client.get("/companies/me/audit", params={"action": "user.deleted"}, headers=world["owner_h"]).json()["data"]
    assert (event["actor_id"], event["actor_name"]) == (str(editor_id), None)


# ─── retention ─────────────────────────────────────────────────

def test_events_older_than_the_retention_are_pruned(seed):
    from app.config.settings import settings
    from app.schema.shared import AuditAction, AuditTarget
    from app.services.shared import audit
    from app.services.shared.audit import AuditService

    now = datetime.now(timezone.utc)
    old_target, kept_target = uuid.uuid4(), uuid.uuid4()
    for target, age in ((old_target, settings.AUDIT_RETENTION_DAYS + 1), (kept_target, settings.AUDIT_RETENTION_DAYS - 1)):
        event = audit.record(seed.db, None, AuditAction.company_updated, AuditTarget.company, target, company_id=None)
        event.occurred_at = now - timedelta(days=age)
    seed.db.commit()

    with db_session() as db:
        assert AuditService.prune(db, now=now) >= 1
    assert events_for(seed, old_target) == []
    assert len(events_for(seed, kept_target)) == 1


def test_the_prune_job_is_scheduled_daily_by_beat():
    from unittest.mock import patch

    from app.celery_app import celery_app
    from app.config.settings import settings
    from app.tasks import maintenance

    entry = celery_app.conf.beat_schedule["prune-audit-events"]
    assert entry["task"] == "app.tasks.maintenance.prune_audit_events"
    assert entry["schedule"] == float(settings.AUDIT_PRUNE_INTERVAL_SECONDS) == 86400.0
    assert settings.AUDIT_RETENTION_DAYS == 90

    fake_db = object.__new__(type("S", (), {"close": lambda self: setattr(self, "closed", True)}))
    with patch.object(maintenance, "session", return_value=fake_db), \
         patch.object(maintenance.AuditService, "prune", return_value=3) as prune:
        assert maintenance.prune_audit_events() == 3
    prune.assert_called_once_with(fake_db)
    assert fake_db.closed

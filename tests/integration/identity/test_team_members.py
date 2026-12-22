import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.db.models.identity import CompanyInvitation, Users
from tests.integration.identity._team import client, invite, live_sessions, new_email, open_session, reload

# ───────────────────────────────────────────────────────────────
# A company's team (plans/rbac-redesign.md phase 3): owners list members, change their company
# role and remove them (deactivate); admins search and change any account. Every change ends
# the user's sessions, and the last-owner rule (§3.6) keeps a company with people in it from
# losing its last owner, whichever route the change comes through.
# ───────────────────────────────────────────────────────────────

MEMBERS = "/companies/me/members"


@pytest.fixture
def team(seed):
    company = seed.company()
    owner = seed.user("manager", company_id=company.id, company_role="owner")
    editor = seed.user("manager", company_id=company.id, company_role="editor")
    return {"seed": seed, "company": company, "owner": owner, "editor": editor, "headers": seed.headers(owner),
            "admin": seed.user("admin")}


def assert_last_owner(res):
    assert res.status_code == 409
    assert res.json()["code"] == "last_owner"


# ─── the members list ──────────────────────────────────────────

def test_an_owner_lists_their_own_team_only(team):
    seed = team["seed"]
    seed.user("manager", company_id=seed.company().id)  # someone else's staff
    removed = seed.user("manager", company_id=team["company"].id, company_role="viewer")
    removed.is_active = False
    seed.db.commit()

    res = client.get(MEMBERS, headers=team["headers"])
    assert res.status_code == 200
    rows = {m["id"]: m for m in res.json()}
    assert set(rows) == {str(team["owner"].id), str(team["editor"].id), str(removed.id)}
    assert rows[str(removed.id)]["is_active"] is False
    assert rows[str(team["editor"].id)]["company_role"] == "editor"


@pytest.mark.parametrize("company_role", ["editor", "viewer"])
def test_only_an_owner_sees_the_team(team, company_role):
    seed = team["seed"]
    headers = seed.headers(seed.user("manager", company_id=team["company"].id, company_role=company_role))
    assert client.get(MEMBERS, headers=headers).status_code == 403


def test_an_admin_has_no_own_team(team):
    res = client.get(MEMBERS, headers=team["seed"].headers(team["admin"]))
    assert (res.status_code, res.json()["code"]) == (403, "no_company")


# ─── changing a role, removing a member ────────────────────────

def test_an_owner_changes_a_members_role_and_ends_their_sessions(team):
    seed, editor = team["seed"], team["editor"]
    open_session(seed, editor)

    res = client.patch(f"{MEMBERS}/{editor.id}", json={"company_role": "viewer"}, headers=team["headers"])
    assert res.status_code == 200
    assert res.json()["company_role"] == "viewer"
    assert reload(seed, Users, editor.id).company_role == "viewer"
    assert live_sessions(seed, editor) == 0


def test_an_unchanged_role_keeps_the_sessions(team):
    seed, editor = team["seed"], team["editor"]
    open_session(seed, editor)
    res = client.patch(f"{MEMBERS}/{editor.id}", json={"company_role": "editor"}, headers=team["headers"])
    assert res.status_code == 200
    assert live_sessions(seed, editor) == 1


def test_removing_a_member_deactivates_them_and_ends_their_sessions(team):
    seed, editor = team["seed"], team["editor"]
    open_session(seed, editor)
    editor_headers = seed.headers(editor)

    res = client.delete(f"{MEMBERS}/{editor.id}", headers=team["headers"])
    assert res.status_code == 200
    assert res.json()["is_active"] is False
    row = reload(seed, Users, editor.id)
    assert (row.is_active, row.company_id) == (False, team["company"].id)
    assert live_sessions(seed, editor) == 0
    assert client.get("/profile/me", headers=editor_headers).status_code == 401


def test_an_owner_cannot_reach_another_companys_staff(team):
    seed = team["seed"]
    outsider = seed.user("manager", company_id=seed.company().id)
    assert client.patch(f"{MEMBERS}/{outsider.id}", json={"company_role": "viewer"}, headers=team["headers"]).status_code == 404
    assert client.delete(f"{MEMBERS}/{outsider.id}", headers=team["headers"]).status_code == 404
    assert reload(seed, Users, outsider.id).is_active is True


# ─── the last owner ────────────────────────────────────────────

def test_the_last_owner_cannot_step_down_while_others_remain(team):
    owner = team["owner"]
    assert_last_owner(client.patch(f"{MEMBERS}/{owner.id}", json={"company_role": "editor"}, headers=team["headers"]))
    assert_last_owner(client.delete(f"{MEMBERS}/{owner.id}", headers=team["headers"]))
    assert reload(team["seed"], Users, owner.id).company_role == "owner"


def test_with_a_second_owner_one_can_step_down(team):
    owner = team["owner"]
    client.patch(f"{MEMBERS}/{team['editor'].id}", json={"company_role": "owner"}, headers=team["headers"])
    res = client.patch(f"{MEMBERS}/{owner.id}", json={"company_role": "editor"}, headers=team["headers"])
    assert res.status_code == 200


def test_an_inactive_owner_does_not_count(team):
    seed = team["seed"]
    other_owner = seed.user("manager", company_id=team["company"].id, company_role="owner")
    other_owner.is_active = False
    seed.db.commit()
    assert_last_owner(client.delete(f"{MEMBERS}/{team['owner'].id}", headers=team["headers"]))


def test_a_lone_owner_may_leave_an_empty_company(seed):
    company = seed.company()
    owner = seed.user("manager", company_id=company.id, company_role="owner")
    res = client.delete(f"{MEMBERS}/{owner.id}", headers=seed.headers(owner))
    assert res.status_code == 200


def test_a_lone_owner_cannot_demote_themselves(seed):
    company = seed.company()
    owner = seed.user("manager", company_id=company.id, company_role="owner")
    assert_last_owner(client.patch(f"{MEMBERS}/{owner.id}", json={"company_role": "viewer"}, headers=seed.headers(owner)))


def test_a_live_invitation_keeps_the_last_owner_in_place(seed):
    company = seed.company()
    owner = seed.user("manager", company_id=company.id, company_role="owner")
    headers = seed.headers(owner)
    sent = invite(headers, new_email())
    assert_last_owner(client.delete(f"{MEMBERS}/{owner.id}", headers=headers))

    row = seed.db.get(CompanyInvitation, uuid.UUID(sent.response.json()["id"]))
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    seed.db.commit()
    assert client.delete(f"{MEMBERS}/{owner.id}", headers=headers).status_code == 200


def test_a_company_that_never_had_an_owner_is_unaffected(seed):
    company = seed.company()
    editor = seed.user("manager", company_id=company.id, company_role="editor")
    seed.user("manager", company_id=company.id, company_role="editor")
    admin = seed.headers(seed.user("admin"))
    assert client.patch(f"/admin/users/{editor.id}", json={"is_active": False}, headers=admin).status_code == 200


def test_the_last_owner_cannot_delete_their_account(team):
    seed = team["seed"]
    assert_last_owner(client.delete("/profile/delete", headers=team["headers"]))
    assert reload(seed, Users, team["owner"].id) is not None
    assert client.delete("/profile/delete", headers=seed.headers(team["editor"])).status_code == 200


def test_the_deprecated_make_admin_keeps_the_last_owner(team):
    res = client.post("/profile/make-admin", json={"user_id": str(team["owner"].id)},
                      headers=team["seed"].headers(team["admin"]))
    assert_last_owner(res)


# ─── admin: the user list ──────────────────────────────────────

def names(res):
    return {u["id"] for u in res.json()["data"]}


def test_an_admin_searches_users_by_name_or_email_in_any_case(team):
    seed = team["seed"]
    tag = uuid.uuid4().hex[:8]
    by_name = seed.save(Users(name=f"Aiko {tag}", email=f"a-{uuid.uuid4()}@example.com", hashed_password="x", role="fan"))
    by_email = seed.save(Users(name="Someone", email=f"x-{tag}@example.com", hashed_password="x", role="fan"))

    res = client.get("/admin/users", params={"q": tag.upper()}, headers=seed.headers(team["admin"]))
    assert res.status_code == 200
    assert names(res) == {str(by_name.id), str(by_email.id)}
    assert res.json()["count"] == 2


def test_like_wildcards_in_the_search_are_literal(team):
    res = client.get("/admin/users", params={"q": "%"}, headers=team["seed"].headers(team["admin"]))
    assert res.json()["count"] == 0


def test_an_admin_filters_users_by_company_and_role(team):
    seed = team["seed"]
    admin = seed.headers(team["admin"])
    res = client.get("/admin/users", params={"company_id": str(team["company"].id)}, headers=admin)
    assert names(res) == {str(team["owner"].id), str(team["editor"].id)}

    res = client.get("/admin/users", params={"company_id": str(team["company"].id), "role": "fan"}, headers=admin)
    assert res.json()["count"] == 0


def test_the_user_list_is_paginated(team):
    seed = team["seed"]
    admin = seed.headers(team["admin"])
    params = {"company_id": str(team["company"].id), "limit": 1}
    first = client.get("/admin/users", params=params | {"page": 1}, headers=admin).json()
    second = client.get("/admin/users", params=params | {"page": 2}, headers=admin).json()
    assert (first["count"], len(first["data"]), len(second["data"])) == (2, 1, 1)
    assert first["data"][0]["id"] != second["data"][0]["id"]


def test_the_user_list_is_admin_only(team):
    assert client.get("/admin/users", headers=team["headers"]).status_code == 403


# ─── admin: changing an account ────────────────────────────────

def patch_user(team, user, body, actor=None):
    seed = team["seed"]
    return client.patch(f"/admin/users/{user.id}", json=body, headers=seed.headers(actor or team["admin"]))


def test_an_admin_deactivates_and_reactivates_an_account(team):
    seed, editor = team["seed"], team["editor"]
    open_session(seed, editor)
    res = patch_user(team, editor, {"is_active": False})
    assert (res.status_code, res.json()["is_active"]) == (200, False)
    assert live_sessions(seed, editor) == 0

    assert patch_user(team, editor, {"is_active": True}).json()["is_active"] is True


def test_an_admin_names_a_companys_owner(team):
    seed, editor = team["seed"], team["editor"]
    open_session(seed, editor)
    res = patch_user(team, editor, {"company_role": "owner"})
    assert res.json()["company_role"] == "owner"
    assert live_sessions(seed, editor) == 0


def test_only_staff_have_a_company_role(team):
    res = patch_user(team, team["seed"].user("fan"), {"company_role": "owner"})
    assert (res.status_code, res.json()["code"]) == (400, "not_company_staff")


def test_promoting_a_manager_to_admin_takes_them_off_the_company(team):
    seed, editor = team["seed"], team["editor"]
    res = patch_user(team, editor, {"role": "admin"})
    assert res.status_code == 200
    row = reload(seed, Users, editor.id)
    assert (row.role, row.is_admin, row.company_id, row.company_role) == ("admin", True, None, None)


def test_demoting_an_admin_to_fan(team):
    seed = team["seed"]
    other_admin = seed.user("admin")
    other_admin.is_admin = True
    seed.db.commit()
    res = patch_user(team, other_admin, {"role": "fan"})
    assert res.status_code == 200
    row = reload(seed, Users, other_admin.id)
    assert (row.role, row.is_admin) == ("fan", False)


def test_an_admin_cannot_demote_or_deactivate_themselves(team):
    admin = team["admin"]
    for body in ({"role": "fan"}, {"is_active": False}):
        res = patch_user(team, admin, body)
        assert (res.status_code, res.json()["code"]) == (400, "cannot_change_self")


@pytest.mark.parametrize("body", [
    {"is_active": False},
    {"role": "admin"},
    {"role": "fan"},
    {"company_role": "viewer"},
])
def test_an_admin_also_keeps_the_last_owner(team, body):
    assert_last_owner(patch_user(team, team["owner"], body))


@pytest.mark.parametrize("body", [{}, {"role": "fan", "company_role": "owner"}, {"role": "manager"}])
def test_an_admin_change_must_be_one_valid_change(team, body):
    assert patch_user(team, team["editor"], body).status_code == 422


def test_changing_accounts_is_admin_only(team):
    assert patch_user(team, team["editor"], {"is_active": False}, actor=team["owner"]).status_code == 403


def test_an_unknown_user_is_404(team):
    res = client.patch(f"/admin/users/{uuid.uuid4()}", json={"is_active": False}, headers=team["seed"].headers(team["admin"]))
    assert res.status_code == 404

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.config.settings import settings
from app.db.models.identity import CompanyInvitation, Users
from app.db.models.talent import ManagementCompany
from app.utils.hashing import hash_token
from tests.integration.identity._team import OWN, accept, admin_path, client, invite, new_email, reload, resend

# ───────────────────────────────────────────────────────────────
# Email invitations (plans/rbac-redesign.md §3.7): an owner or an admin invites an email with a
# company role; the invitee opens the emailed link, previews it and accepts it, which creates a
# verified manager account on the company. Tokens are single-use, expire, and can be revoked
# or re-sent; the invite response never tells whether the email already has an account.
# ───────────────────────────────────────────────────────────────


@pytest.fixture
def team(seed):
    company = seed.company()
    owner = seed.user("manager", company_id=company.id, company_role="owner")
    return {"seed": seed, "company": company, "owner": owner, "headers": seed.headers(owner)}


def preview(token):
    return client.get("/invitations/preview", params={"token": token})


# ─── the round trip ────────────────────────────────────────────

def test_an_invitee_joins_the_company_with_the_invited_role(team):
    seed, email = team["seed"], new_email()

    sent = invite(team["headers"], email, "viewer")
    assert sent.response.status_code == 201
    body = sent.response.json()
    assert (body["email"], body["company_role"], body["company_id"]) == (email, "viewer", str(team["company"].id))
    assert body["invited_by"] == str(team["owner"].id)
    assert body["is_expired"] is False

    (to, _, email_body), = sent.emails
    assert to == email
    assert f"{settings.FRONTEND_BASE_URL}/invite/accept?token={sent.token}" in email_body

    shown = preview(sent.token)
    assert shown.status_code == 200
    assert shown.json() | {"expires_at": None} == {
        "company_name": team["company"].name, "email": email, "company_role": "viewer", "expires_at": None,
    }

    res = accept(seed, sent.token, name="New Viewer", password="secret123")
    assert res.status_code == 201
    user = res.json()
    assert (user["email"], user["name"], user["role"]) == (email, "New Viewer", "manager")
    assert (user["company_id"], user["company_role"]) == (str(team["company"].id), "viewer")
    assert user["is_verified"] is True

    login = client.post("/account/login", data={"username": email, "password": "secret123"})
    assert login.status_code == 200
    me = client.get("/profile/me", headers={"Authorization": f"Bearer {login.json()['access_token']}"})
    assert me.json()["company_role"] == "viewer"

    assert client.get(OWN, headers=team["headers"]).json() == []


def test_only_a_hash_of_the_token_is_stored(team):
    sent = invite(team["headers"], new_email())
    row = reload(team["seed"], CompanyInvitation, uuid.UUID(sent.response.json()["id"]))
    assert row.token_hash == hash_token(sent.token)
    assert sent.token not in row.token_hash


def test_an_invitation_lasts_seven_days(team):
    sent = invite(team["headers"], new_email())
    expires = datetime.fromisoformat(sent.response.json()["expires_at"])
    created = datetime.fromisoformat(sent.response.json()["created_at"])
    assert timedelta(days=7) - timedelta(minutes=1) < expires - created < timedelta(days=7) + timedelta(minutes=1)


def test_the_email_is_stored_lower_cased(team):
    email = new_email()
    sent = invite(team["headers"], email.upper())
    assert sent.response.json()["email"] == email
    assert accept(team["seed"], sent.token).json()["email"] == email


def test_an_owner_may_invite_another_owner_who_can_then_invite(team):
    seed = team["seed"]
    sent = invite(team["headers"], new_email(), "owner")
    owner2 = reload(seed, Users, uuid.UUID(accept(seed, sent.token).json()["id"]))
    assert invite(seed.headers(owner2), new_email()).response.status_code == 201


# ─── no account enumeration ────────────────────────────────────

def test_inviting_a_registered_email_looks_the_same_and_fails_only_on_accept(team):
    seed = team["seed"]
    registered = seed.user("fan")

    known = invite(team["headers"], registered.email)
    unknown = invite(team["headers"], new_email())
    assert known.response.status_code == unknown.response.status_code == 201
    assert known.response.json().keys() == unknown.response.json().keys()
    assert len(known.emails) == len(unknown.emails) == 1

    res = accept(seed, known.token)
    assert res.status_code == 409
    assert res.json()["code"] == "email_in_use"
    assert preview(known.token).status_code == 200  # still pending: an admin can sort it out


def test_an_existing_account_is_matched_whatever_its_case(team):
    seed = team["seed"]
    email = new_email()
    seed.save(Users(name="Mixed", email=email.replace("invitee", "Invitee"), hashed_password="x", role="fan"))
    res = accept(seed, invite(team["headers"], email).token)
    assert (res.status_code, res.json()["code"]) == (409, "email_in_use")


# ─── single use, expiry, revoke, resend ────────────────────────

def assert_invalid(res):
    assert res.status_code == 400
    assert res.json()["code"] == "invitation_invalid"


def test_a_token_can_be_accepted_once(team):
    seed = team["seed"]
    token = invite(team["headers"], new_email()).token
    assert accept(seed, token).status_code == 201
    assert_invalid(accept(seed, token, name="Second"))
    assert_invalid(preview(token))


def test_an_unknown_token_is_invalid(team):
    assert_invalid(preview("not-a-token"))
    assert_invalid(accept(team["seed"], "not-a-token"))


def expire(seed, invitation_id):
    row = seed.db.get(CompanyInvitation, uuid.UUID(invitation_id))
    row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    seed.db.commit()


def test_an_expired_invitation_is_invalid_but_still_listed(team):
    seed = team["seed"]
    sent = invite(team["headers"], new_email())
    expire(seed, sent.response.json()["id"])

    assert_invalid(preview(sent.token))
    assert_invalid(accept(seed, sent.token))
    listed, = client.get(OWN, headers=team["headers"]).json()
    assert listed["is_expired"] is True


def test_inviting_again_replaces_an_expired_invitation(team):
    seed, email = team["seed"], new_email()
    old = invite(team["headers"], email)
    expire(seed, old.response.json()["id"])

    new = invite(team["headers"], email)
    assert new.response.status_code == 201
    assert reload(seed, CompanyInvitation, uuid.UUID(old.response.json()["id"])).revoked_at is not None
    assert [i["id"] for i in client.get(OWN, headers=team["headers"]).json()] == [new.response.json()["id"]]


def test_a_second_live_invitation_for_the_same_email_is_refused(team):
    email = new_email()
    invite(team["headers"], email)
    res = invite(team["headers"], email.upper()).response
    assert (res.status_code, res.json()["code"]) == (409, "invitation_pending")


def test_a_revoked_invitation_is_invalid_and_unlisted(team):
    seed = team["seed"]
    sent = invite(team["headers"], new_email())
    res = client.delete(f"{OWN}/{sent.response.json()['id']}", headers=team["headers"])
    assert res.status_code == 200

    assert_invalid(accept(seed, sent.token))
    assert client.get(OWN, headers=team["headers"]).json() == []
    assert client.delete(f"{OWN}/{sent.response.json()['id']}", headers=team["headers"]).status_code == 404


def test_resending_issues_a_new_token_and_kills_the_old_one(team):
    seed = team["seed"]
    first = invite(team["headers"], new_email(), "viewer")
    again = resend(team["headers"], first.response.json()["id"])
    assert again.response.status_code == 200
    assert again.response.json()["id"] != first.response.json()["id"]
    assert again.response.json()["company_role"] == "viewer"
    assert again.token != first.token

    assert_invalid(preview(first.token))
    assert [i["id"] for i in client.get(OWN, headers=team["headers"]).json()] == [again.response.json()["id"]]
    assert accept(seed, again.token).status_code == 201


# ─── a deactivated company ─────────────────────────────────────

def test_an_invitation_to_a_company_deactivated_since_is_invalid(team):
    seed = team["seed"]
    token = invite(team["headers"], new_email()).token
    team["company"].is_active = False
    seed.db.commit()

    assert_invalid(preview(token))
    assert_invalid(accept(seed, token))


def test_nobody_can_invite_to_a_deactivated_company(team):
    seed = team["seed"]
    team["company"].is_active = False
    seed.db.commit()
    res = invite(seed.headers(seed.user("admin")), new_email(), path=admin_path(team["company"].id)).response
    assert (res.status_code, res.json()["code"]) == (409, "company_inactive")


# ─── who may invite ────────────────────────────────────────────

@pytest.mark.parametrize("company_role", ["editor", "viewer"])
def test_only_an_owner_manages_invitations(team, company_role):
    seed = team["seed"]
    headers = seed.headers(seed.user("manager", company_id=team["company"].id, company_role=company_role))
    res = invite(headers, new_email()).response
    assert res.status_code == 403
    assert client.get(OWN, headers=headers).status_code == 403


def test_a_fan_cannot_invite(team):
    seed = team["seed"]
    assert invite(seed.headers(seed.user("fan")), new_email()).response.status_code == 403


def test_an_admin_has_no_own_company_to_invite_to(team):
    seed = team["seed"]
    res = invite(seed.headers(seed.user("admin")), new_email()).response
    assert (res.status_code, res.json()["code"]) == (403, "no_company")


def test_an_owner_cannot_touch_another_companys_invitation(team):
    seed = team["seed"]
    other = seed.company()
    other_owner = seed.user("manager", company_id=other.id, company_role="owner")
    theirs = invite(seed.headers(other_owner), new_email()).response.json()["id"]

    assert resend(team["headers"], theirs).response.status_code == 404
    assert client.delete(f"{OWN}/{theirs}", headers=team["headers"]).status_code == 404
    assert client.get(OWN, headers=team["headers"]).json() == []


# ─── an admin, for any company ─────────────────────────────────

def test_an_admin_invites_a_new_companys_first_owner(seed):
    company = seed.company()
    admin = seed.headers(seed.user("admin"))
    path = admin_path(company.id)

    sent = invite(admin, new_email(), "owner", path=path)
    assert sent.response.status_code == 201
    assert [i["id"] for i in client.get(path, headers=admin).json()] == [sent.response.json()["id"]]

    again = resend(admin, sent.response.json()["id"], path=path)
    assert again.response.status_code == 200
    assert client.delete(f"{path}/{again.response.json()['id']}", headers=admin).status_code == 200
    assert client.get(path, headers=admin).json() == []

    owner = invite(admin, new_email(), "owner", path=path)
    assert accept(seed, owner.token).json()["company_role"] == "owner"


def test_an_admin_inviting_to_a_missing_company_gets_404(seed):
    admin = seed.headers(seed.user("admin"))
    assert invite(admin, new_email(), path=admin_path(uuid.uuid4())).response.status_code == 404
    assert client.get(admin_path(uuid.uuid4()), headers=admin).status_code == 404


def test_the_admin_invitation_routes_are_admin_only(team):
    res = invite(team["headers"], new_email(), path=admin_path(team["company"].id)).response
    assert res.status_code == 403


def test_the_company_name_is_escaped_in_the_email(seed):
    company = seed.save(ManagementCompany(name=f"<b>Evil</b> {uuid.uuid4()}"))
    owner = seed.user("manager", company_id=company.id, company_role="owner")
    (_, _, body), = invite(seed.headers(owner), new_email()).emails
    assert "&lt;b&gt;Evil&lt;/b&gt;" in body
    assert "<b>Evil</b>" not in body

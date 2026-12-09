from sqlalchemy import func

from app.db.models.identity import Users
from tests.integration._concurrency import run_concurrently
from tests.integration.identity._team import accept, client, invite, new_email, reload

# ───────────────────────────────────────────────────────────────
# Races the locks in the team code exist for: two owners demoting each other at once (the
# company row lock behind the last-owner rule), one token accepted twice at once (the invitation
# row lock), and the last owner leaving while an invitation is being accepted (both take the
# company row lock).
# ───────────────────────────────────────────────────────────────

MEMBERS = "/companies/me/members"
ROUNDS = 5


def active_owners(seed, company_id) -> int:
    seed.db.expire_all()
    return seed.db.query(func.count(Users.id)).filter(
        Users.company_id == company_id, Users.is_active.is_(True), Users.company_role == "owner",
    ).scalar()


def test_two_owners_demoting_each_other_leave_one_owner(seed):
    for _ in range(ROUNDS):
        company = seed.company()
        a = seed.user("manager", company_id=company.id, company_role="owner")
        b = seed.user("manager", company_id=company.id, company_role="owner")
        seed.user("manager", company_id=company.id, company_role="editor")

        outcomes = run_concurrently([
            lambda a=a, b=b: client.patch(f"{MEMBERS}/{b.id}", json={"company_role": "editor"}, headers=seed.headers(a)),
            lambda a=a, b=b: client.patch(f"{MEMBERS}/{a.id}", json={"company_role": "editor"}, headers=seed.headers(b)),
        ])
        statuses = sorted(o.result.status_code for o in outcomes)
        # The loser is refused by the rule (409), or, if its request started after the winner
        # committed, by the gate: it is no longer an owner (403).
        assert statuses in ([200, 403], [200, 409]), statuses
        assert active_owners(seed, company.id) == 1


def test_a_token_accepted_twice_at_once_makes_one_account(seed):
    company = seed.company()
    owner = seed.user("manager", company_id=company.id, company_role="owner")
    for _ in range(ROUNDS):
        email = new_email()
        token = invite(seed.headers(owner), email).token

        outcomes = run_concurrently([
            lambda token=token: accept(seed, token, name="first"),
            lambda token=token: accept(seed, token, name="second"),
        ])
        statuses = sorted(o.result.status_code for o in outcomes)
        assert statuses == [201, 400], statuses
        assert seed.db.query(func.count(Users.id)).filter(Users.email == email).scalar() == 1


def test_the_last_owner_cannot_leave_while_an_invitation_is_being_accepted(seed):
    for _ in range(ROUNDS):
        company = seed.company()
        owner = seed.user("manager", company_id=company.id, company_role="owner")
        token = invite(seed.headers(owner), new_email()).token

        leave, join = run_concurrently([
            lambda owner=owner: client.delete(f"{MEMBERS}/{owner.id}", headers=seed.headers(owner)),
            lambda token=token: accept(seed, token),
        ])
        # Whichever runs first, the other sees it: the invitation, or the member it became.
        assert (leave.result.status_code, join.result.status_code) == (409, 201)
        assert reload(seed, Users, owner.id).is_active is True


def test_the_last_owner_leaving_while_inviting_never_leaves_an_ownerless_invitation(seed):
    for _ in range(ROUNDS):
        company = seed.company()
        owner = seed.user("manager", company_id=company.id, company_role="owner")
        headers = seed.headers(owner)

        leave, sent = run_concurrently([
            lambda headers=headers, owner=owner: client.delete(f"{MEMBERS}/{owner.id}", headers=headers),
            lambda headers=headers: invite(headers, new_email()).response,
        ])
        # Either the invitation came first and keeps the owner in place, or the owner left first
        # and can no longer invite (403 under the company lock, 401 if the request started after).
        assert (leave.result.status_code, sent.result.status_code) in {(409, 201), (200, 403), (200, 401)}

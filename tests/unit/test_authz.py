import uuid
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.authz import CompanyScope, Permission, PermissionKind, Principal, authorize, authorize_shared, scope_for
from app.authz.deps import require
from app.authz.roles import ROLE_PERMISSIONS
from app.exception.common import ForbiddenError
from app.schema.identity import CompanyRole, UserRole

# ───────────────────────────────────────────────────────────────
# app/authz: the permission matrix, company checks and list scopes (plans/rbac-redesign.md §3.4,
# §3.5). Pure functions over a Principal, so no database.
# ───────────────────────────────────────────────────────────────

COMPANY = uuid.uuid4()
OTHER = uuid.uuid4()


def user(role, company_id=None, is_active=True, company_role="editor", company_active=True):
    """A user row as Principal.from_user reads it; a manager with a company gets a role and a
    company, like the database requires."""
    has_company = company_id is not None
    return SimpleNamespace(
        id=uuid.uuid4(), role=role, company_id=company_id, is_active=is_active,
        company_role=company_role if has_company else None,
        company=SimpleNamespace(is_active=company_active) if has_company else None,
    )


def staff(company_role: CompanyRole, company_id=COMPANY) -> Principal:
    return Principal(uuid.uuid4(), UserRole.manager, company_id, company_role, ROLE_PERMISSIONS[company_role])


ADMIN = Principal.from_user(user("admin"))
OWNER = staff(CompanyRole.owner)
EDITOR = staff(CompanyRole.editor)
VIEWER = staff(CompanyRole.viewer)
FAN = Principal.from_user(user("fan"))
ORPHAN = Principal.from_user(user("manager"))  # a manager whose company is gone

P = Permission
EDITOR_PERMISSIONS = {P.console_read, P.buyer_read, P.talent_manage, P.event_manage, P.lottery_draw,
                      P.product_manage, P.order_fulfil, P.lookup_manage}
EXPECTED = {
    "admin": set(Permission),
    "owner": EDITOR_PERMISSIONS | {P.members_manage, P.audit_read},
    "editor": EDITOR_PERMISSIONS,
    "viewer": {P.console_read},
    "fan": set(),
    "orphan": set(),
}
PRINCIPALS = {"admin": ADMIN, "owner": OWNER, "editor": EDITOR, "viewer": VIEWER, "fan": FAN, "orphan": ORPHAN}


# ─── the matrix ────────────────────────────────────────────────

@pytest.mark.parametrize("who", list(EXPECTED))
@pytest.mark.parametrize("permission", list(Permission))
def test_the_matrix(who, permission):
    assert PRINCIPALS[who].has(permission) == (permission in EXPECTED[who])


def test_no_company_role_holds_a_platform_permission():
    for permissions in ROLE_PERMISSIONS.values():
        assert not any(p.kind == PermissionKind.platform for p in permissions)


@pytest.mark.parametrize("permission, kind", [
    (P.console_read, PermissionKind.company),
    (P.buyer_read, PermissionKind.company),
    (P.lookup_manage, PermissionKind.shared),
    (P.platform_catalog, PermissionKind.platform),
    (P.platform_users, PermissionKind.platform),
])
def test_permission_kinds(permission, kind):
    assert permission.kind == kind


# ─── Principal.from_user ───────────────────────────────────────

@pytest.mark.parametrize("company_role", ["owner", "editor", "viewer"])
def test_a_managers_permissions_come_from_their_stored_company_role(company_role):
    principal = Principal.from_user(user("manager", COMPANY, company_role=company_role))
    assert (principal.company_id, principal.company_role) == (COMPANY, CompanyRole(company_role))
    assert principal.permissions == EXPECTED[company_role]


def test_a_deactivated_company_leaves_its_staff_nothing():
    principal = Principal.from_user(user("manager", COMPANY, company_role="owner", company_active=False))
    assert principal.permissions == frozenset() and not principal.company_active
    with pytest.raises(ForbiddenError):
        authorize(principal, P.talent_manage, COMPANY)
    assert scope_for(principal, P.console_read) == CompanyScope.nothing()


def test_roles_given_as_strings_or_enums_mean_the_same():
    assert Principal.from_user(user(UserRole.admin)).is_admin
    assert Principal.from_user(user("admin")).is_admin
    assert not Principal.from_user(user("manager", COMPANY)).is_admin


@pytest.mark.parametrize("role, company_id", [("admin", None), ("manager", COMPANY)])
def test_a_deactivated_user_holds_nothing(role, company_id):
    # The Celery draw task loads its user itself, so this is where deactivation counts there.
    principal = Principal.from_user(user(role, company_id, is_active=False))
    assert principal.permissions == frozenset()
    assert not principal.is_admin  # not even an admin's early pass
    with pytest.raises(ForbiddenError):
        authorize(principal, P.lottery_draw, company_id)
    assert scope_for(principal, P.console_read) == CompanyScope.nothing()


def test_an_admin_never_carries_a_company():
    assert Principal.from_user(user("admin", COMPANY)).company_id is None


# ─── authorize ─────────────────────────────────────────────────

def test_an_admin_may_act_on_any_company_and_on_platform_resources():
    for company_id in (COMPANY, OTHER, None):
        authorize(ADMIN, P.product_manage, company_id)


def test_staff_act_on_their_own_company_only():
    authorize(EDITOR, P.event_manage, COMPANY)
    with pytest.raises(ForbiddenError):
        authorize(EDITOR, P.event_manage, OTHER)


def test_a_resource_without_a_company_belongs_to_the_platform():
    with pytest.raises(ForbiddenError):
        authorize(OWNER, P.product_manage, None)


def test_the_permission_is_needed_even_in_the_own_company():
    with pytest.raises(ForbiddenError):
        authorize(VIEWER, P.talent_manage, COMPANY)
    with pytest.raises(ForbiddenError):
        authorize(EDITOR, P.members_manage, COMPANY)


@pytest.mark.parametrize("who", ["fan", "orphan"])
def test_no_company_means_no_company_check_passes(who):
    with pytest.raises(ForbiddenError):
        authorize(PRINCIPALS[who], P.console_read, COMPANY)
    with pytest.raises(ForbiddenError):
        authorize(PRINCIPALS[who], P.console_read, None)


def test_authorize_takes_a_user_row_too():
    authorize(user("manager", COMPANY), P.talent_manage, COMPANY)
    with pytest.raises(ForbiddenError):
        authorize(user("manager", COMPANY), P.talent_manage, OTHER)


def test_a_lazy_company_is_only_looked_up_when_it_matters():
    calls = []

    def lookup():
        calls.append(1)
        return COMPANY

    authorize(ADMIN, P.product_manage, lookup)
    with pytest.raises(ForbiddenError):
        authorize(FAN, P.product_manage, lookup)
    assert calls == []  # an admin passes and a fan fails without it
    authorize(EDITOR, P.product_manage, lookup)
    assert calls == [1]


def test_the_callers_message_is_kept():
    with pytest.raises(ForbiddenError, match="own company's idols"):
        authorize(EDITOR, P.talent_manage, OTHER, "Managers can only manage their own company's idols")


# ─── authorize_shared ──────────────────────────────────────────

def test_shared_lookups_need_the_permission_but_no_company():
    authorize_shared(EDITOR, P.lookup_manage)
    authorize_shared(ADMIN, P.lookup_manage)
    for who in ("viewer", "fan", "orphan"):
        with pytest.raises(ForbiddenError):
            authorize_shared(PRINCIPALS[who], P.lookup_manage)


def test_authorize_shared_refuses_a_company_permission():
    with pytest.raises(ValueError):
        authorize_shared(EDITOR, P.product_manage)


# ─── scope_for ─────────────────────────────────────────────────

def test_an_admin_sees_every_company_or_the_one_asked_for_with_ownerless_products():
    assert scope_for(ADMIN, P.console_read) == CompanyScope.all_companies()
    assert scope_for(ADMIN, P.console_read, OTHER) == CompanyScope.only(OTHER, include_ownerless=True)


def test_staff_see_their_own_company_whatever_they_ask_for():
    expected = CompanyScope.only(COMPANY, include_ownerless=False)
    assert scope_for(EDITOR, P.console_read) == expected
    assert scope_for(EDITOR, P.console_read, OTHER) == expected


@pytest.mark.parametrize("who, permission", [("fan", P.console_read), ("orphan", P.console_read), ("viewer", P.buyer_read)])
def test_no_permission_or_no_company_sees_nothing(who, permission):
    assert scope_for(PRINCIPALS[who], permission) == CompanyScope.nothing()


def test_what_a_scope_allows():
    own = CompanyScope.only(COMPANY, include_ownerless=False)
    assert own.allows(COMPANY) and not own.allows(OTHER) and not own.allows(None)
    assert CompanyScope.only(COMPANY, include_ownerless=True).allows(None)
    assert CompanyScope.all_companies().allows(OTHER) and CompanyScope.all_companies().allows(None)
    assert not CompanyScope.nothing().allows(COMPANY)


# ─── require(): the route gate ─────────────────────────────────

def gate(permission, who):
    return require(permission)(current_user=who)


def test_the_gate_lets_holders_through_and_returns_the_user():
    manager = user("manager", COMPANY)
    assert gate(P.talent_manage, manager) is manager
    admin = user("admin")
    assert gate(P.platform_catalog, admin) is admin


@pytest.mark.parametrize("permission, who, detail, code, missing", [
    (P.platform_catalog, user("manager", COMPANY), "Admin access required", "forbidden", "platform.catalog"),
    (P.platform_catalog, user("manager"), "Admin access required", "forbidden", "platform.catalog"),
    (P.talent_manage, user("fan"), "Manager or admin access required", "forbidden", "talent.manage"),
    (P.talent_manage, user("manager"), "This manager account is not attached to a company", "no_company", None),
    (P.talent_manage, user("manager", COMPANY, company_active=False), "This manager's company is deactivated", "company_inactive", None),
    (P.talent_manage, user("manager", COMPANY, company_role="viewer"), "Missing permission: talent.manage", "forbidden", "talent.manage"),
])
def test_the_gate_keeps_its_refusals_and_names_the_missing_permission(permission, who, detail, code, missing):
    with pytest.raises(HTTPException) as exc:
        gate(permission, who)
    assert exc.value.status_code == 403
    assert exc.value.detail == detail
    assert exc.value.code == code
    assert exc.value.permission == missing


def test_authorize_names_the_permission_it_refused():
    viewer = user("manager", COMPANY, company_role="viewer")
    with pytest.raises(ForbiddenError) as missing:
        authorize(viewer, P.talent_manage, COMPANY)
    with pytest.raises(ForbiddenError) as shared:
        authorize_shared(viewer, P.lookup_manage)
    assert (missing.value.code, missing.value.permission) == ("forbidden", "talent.manage")
    assert (shared.value.code, shared.value.permission) == ("forbidden", "lookup.manage")


def test_authorize_refuses_another_companys_or_the_platforms_resource_as_other_company():
    editor = user("manager", COMPANY)
    with pytest.raises(ForbiddenError) as theirs:
        authorize(editor, P.talent_manage, OTHER)
    with pytest.raises(ForbiddenError) as platform:
        authorize(editor, P.product_manage, None)
    # The caller holds the permission, so the refusal names none.
    assert (theirs.value.code, theirs.value.permission) == ("other_company", None)
    assert (platform.value.code, platform.value.permission) == ("other_company", None)


def test_one_gate_per_permission_marked_for_the_coverage_test():
    assert require(P.event_manage) is require(P.event_manage)
    assert require(P.event_manage).authz_permission == P.event_manage
    assert require(P.event_manage).__name__ == "require_event_manage"

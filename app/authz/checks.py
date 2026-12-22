import uuid
from collections.abc import Callable

from app.authz.permissions import Permission, PermissionKind
from app.authz.principal import Principal, as_principal
from app.authz.scope import CompanyScope
from app.db.models.identity import Users
from app.exception.common import ForbiddenError

Actor = Principal | Users


CompanyRef = uuid.UUID | None | Callable[[], uuid.UUID | None]


def authorize(actor: Actor, permission: Permission, company_id: CompanyRef, message: str | None = None) -> None:
    """Raise ForbiddenError unless the actor may use `permission` on a resource of `company_id`.

    Admins may act on any company. Anyone else needs the permission (else `forbidden`, naming it)
    and the resource's company must be theirs (else `other_company`, naming none: they hold it);
    a resource whose company can't be resolved (None) belongs to the platform, so only an admin
    passes. `company_id` may be a function, called only when the answer matters (not for an
    admin), so a lookup is skipped when it isn't needed."""
    principal = as_principal(actor)
    if principal.is_admin:
        return
    if not principal.has(permission):
        raise ForbiddenError(message or f"Missing permission: {permission.value}", permission=permission.value)
    if callable(company_id):
        company_id = company_id()
    if company_id is None or company_id != principal.company_id:
        raise ForbiddenError(message or "This belongs to another company or to the platform", code="other_company")


def authorize_shared(actor: Actor, permission: Permission, message: str | None = None) -> None:
    """For the lookup tables every company shares: holding the permission is enough."""
    if permission.kind != PermissionKind.shared:
        raise ValueError(f"{permission.value} is not a shared permission")
    if not as_principal(actor).has(permission):
        raise ForbiddenError(message or f"Missing permission: {permission.value}", permission=permission.value)


def is_allowed(actor: Actor, permission: Permission, company_id: CompanyRef) -> bool:
    try:
        authorize(actor, permission, company_id)
    except ForbiddenError:
        return False
    return True


def scope_for(actor: Actor, permission: Permission, requested_company_id: uuid.UUID | None = None) -> CompanyScope:
    """The companies a list may show the actor. An admin gets every company, or the one they ask
    for, with the platform's ownerless products; anyone else only their own company, whatever they
    ask for, and nothing without a company or the permission."""
    principal = as_principal(actor)
    if principal.is_admin:
        if requested_company_id is None:
            return CompanyScope.all_companies()
        return CompanyScope.only(requested_company_id, include_ownerless=True)
    if not principal.has(permission) or principal.company_id is None:
        return CompanyScope.nothing()
    return CompanyScope.only(principal.company_id, include_ownerless=False)

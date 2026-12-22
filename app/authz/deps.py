from collections.abc import Callable
from functools import cache

from fastapi import Depends

from app.authz.permissions import Permission, PermissionKind
from app.authz.principal import Principal
from app.db.models.identity import Users
from app.deps.auth import get_current_user
from app.exception.handlers import ApiHTTPException
from app.schema.identity import UserRole


def get_principal(current_user: Users = Depends(get_current_user)) -> Principal:
    return Principal.from_user(current_user)


@cache
def require(permission: Permission) -> Callable[..., Users]:
    """Route gate: the caller must hold `permission` for at least one company (admins hold every
    permission). Which company the resource belongs to is checked in the service.

    Returns the user, so handlers keep receiving `Users`. One dependency per permission, marked
    with `authz_permission` for the route coverage test."""

    def dependency(current_user: Users = Depends(get_current_user)) -> Users:
        principal = Principal.from_user(current_user)
        if principal.has(permission):
            return current_user
        if permission.kind == PermissionKind.platform:
            raise ApiHTTPException(status_code=403, detail="Admin access required", code="forbidden",
                                   permission=permission.value)
        if principal.role == UserRole.manager and principal.company_id is None:
            raise ApiHTTPException(status_code=403, detail="This manager account is not attached to a company", code="no_company")
        if principal.role == UserRole.manager and not principal.company_active:
            raise ApiHTTPException(status_code=403, detail="This manager's company is deactivated", code="company_inactive")
        if principal.role == UserRole.fan:
            raise ApiHTTPException(status_code=403, detail="Manager or admin access required", code="forbidden",
                                   permission=permission.value)
        raise ApiHTTPException(status_code=403, detail=f"Missing permission: {permission.value}", code="forbidden",
                               permission=permission.value)

    dependency.__name__ = f"require_{permission.name}"
    dependency.authz_permission = permission
    return dependency

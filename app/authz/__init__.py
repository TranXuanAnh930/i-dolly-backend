"""Authorization: who may do what to which company's resources (plans/rbac-redesign.md §3.5).

Services call `authorize` / `authorize_shared` / `scope_for` (no FastAPI here); routers gate with
`app.authz.deps.require(Permission.X)`."""

from app.authz.checks import authorize, authorize_shared, is_allowed, scope_for
from app.authz.permissions import Permission, PermissionKind
from app.authz.principal import Principal, as_principal
from app.authz.scope import CompanyScope, ScopeKind

__all__ = [
    "CompanyScope",
    "Permission",
    "PermissionKind",
    "Principal",
    "ScopeKind",
    "as_principal",
    "authorize",
    "authorize_shared",
    "is_allowed",
    "scope_for",
]

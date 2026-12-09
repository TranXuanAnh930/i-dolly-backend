import uuid
from dataclasses import dataclass

from app.authz.permissions import Permission
from app.authz.roles import ADMIN_PERMISSIONS, ROLE_PERMISSIONS
from app.db.models.identity import Users
from app.schema.identity import CompanyRole, UserRole


@dataclass(frozen=True)
class Principal:
    """Who is acting and what they may do. Built from a user row, so the Celery tasks build one
    the same way the request path does."""

    user_id: uuid.UUID
    role: UserRole
    company_id: uuid.UUID | None
    company_role: CompanyRole | None
    permissions: frozenset[Permission]
    active: bool = True
    company_active: bool = True  # false: the company is deactivated, so its staff hold nothing

    @property
    def is_admin(self) -> bool:
        return self.role == UserRole.admin and self.active

    def has(self, permission: Permission) -> bool:
        return permission in self.permissions

    @classmethod
    def from_user(cls, user: Users) -> "Principal":
        role = UserRole(user.role)
        if not user.is_active:
            # Requests never get here (get_current_user refuses them), but the Celery tasks load
            # the user themselves.
            return cls(user.id, role, None, None, frozenset(), active=False)
        if role == UserRole.admin:
            return cls(user.id, role, None, None, ADMIN_PERMISSIONS)
        if role == UserRole.manager and user.company_id is not None and user.company_role is not None:
            company_role = CompanyRole(user.company_role)
            if user.company is not None and not user.company.is_active:
                return cls(user.id, role, user.company_id, company_role, frozenset(), company_active=False)
            return cls(user.id, role, user.company_id, company_role, ROLE_PERMISSIONS[company_role])
        return cls(user.id, role, None, None, frozenset())


def as_principal(actor: "Principal | Users") -> Principal:
    return actor if isinstance(actor, Principal) else Principal.from_user(actor)

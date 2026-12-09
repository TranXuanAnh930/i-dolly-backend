"""Platform user management for admins (plans/rbac-redesign.md phase 3)."""

import uuid

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.db.models.identity import Users
from app.exception.common import BadRequestError, NotFoundError
from app.schema.identity import AdminUserUpdate, CompanyRole, UserRole
from app.schema.shared import AuditAction, AuditTarget
from app.services.identity.membership import ensure_owner_remains, revoke_sessions
from app.services.shared import audit


def _like_pattern(q: str) -> str:
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _record_changes(db: Session, actor: Users, user: Users, *, role: UserRole, company_id: uuid.UUID | None,
                    company_role: CompanyRole | None, is_active: bool) -> None:
    """One audit event per kind of change, all under the company the user was on."""
    def event(action: AuditAction, before: dict, after: dict) -> None:
        audit.record(db, actor, action, AuditTarget.user, user.id, company_id=user.company_id,
                     changes=audit.diff(before, after))

    if is_active != user.is_active:
        event(AuditAction.user_reactivated if is_active else AuditAction.user_deactivated,
              {"is_active": user.is_active}, {"is_active": is_active})
    if role != user.role:
        event(AuditAction.user_role_changed,
              {"role": user.role, "company_id": user.company_id, "company_role": user.company_role},
              {"role": role, "company_id": company_id, "company_role": company_role})
    elif company_role != user.company_role:
        event(AuditAction.member_role_changed, {"company_role": user.company_role}, {"company_role": company_role})


class AdminUserService:

    @staticmethod
    def list_users(db: Session, *, q: str | None, role: UserRole | None, company_id: uuid.UUID | None,
                   page: int, limit: int) -> tuple[int, list[Users]]:
        """Users matching every filter given (`q`: part of the name or email, any case), newest
        first; returns (total count, this page)."""
        query = db.query(Users)
        if q:
            pattern = _like_pattern(q.strip())
            query = query.filter(or_(Users.name.ilike(pattern, escape="\\"), Users.email.ilike(pattern, escape="\\")))
        if role is not None:
            query = query.filter(Users.role == role)
        if company_id is not None:
            query = query.filter(Users.company_id == company_id)
        count = query.count()
        users = query.order_by(Users.created_at.desc(), Users.id).offset((page - 1) * limit).limit(limit).all()
        return count, users

    @staticmethod
    def update_user(db: Session, actor: Users, user_id: uuid.UUID, data: AdminUserUpdate) -> Users:
        """Activate/deactivate, change a manager's company role, or switch the account to admin or
        fan (which takes it off its company). Any change ends the user's sessions. An admin can't
        demote or deactivate themselves; the last-owner rule applies."""
        user = db.get(Users, user_id)
        if user is None:
            raise NotFoundError("User not found")

        role, company_id, company_role, is_active = user.role, user.company_id, user.company_role, user.is_active
        if data.company_role is not None:
            if user.company_id is None:
                raise BadRequestError("Only a company's staff have a company role", code="not_company_staff")
            company_role = data.company_role
        if data.role is not None and data.role.value != user.role.value:
            role, company_id, company_role = UserRole(data.role.value), None, None
        if data.is_active is not None:
            is_active = data.is_active

        if (role, company_id, company_role, is_active) == (user.role, user.company_id, user.company_role, user.is_active):
            return user
        if user.id == actor.id and (role != user.role or not is_active):
            raise BadRequestError("Admins can't demote or deactivate themselves", code="cannot_change_self")

        stays_member = is_active and company_id is not None and company_id == user.company_id
        ensure_owner_remains(db, user, stays_owner=stays_member and company_role == CompanyRole.owner,
                             stays_member=stays_member)
        _record_changes(db, actor, user, role=role, company_id=company_id, company_role=company_role, is_active=is_active)
        user.role = role
        user.is_admin = role == UserRole.admin  # deprecated column, kept in sync
        user.company_id = company_id
        user.company_role = company_role
        user.is_active = is_active
        revoke_sessions(db, user.id)
        db.commit()
        db.refresh(user)
        return user

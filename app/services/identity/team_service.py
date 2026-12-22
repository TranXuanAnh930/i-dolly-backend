"""A company's members, managed by its owners (plans/rbac-redesign.md phase 3)."""

import uuid

from sqlalchemy.orm import Session

from app.authz import Permission, authorize
from app.db.models.identity import Users
from app.exception.common import ForbiddenError, NotFoundError
from app.schema.identity import CompanyRole
from app.schema.shared import AuditAction, AuditTarget
from app.services.identity.membership import ensure_owner_remains, revoke_sessions
from app.services.shared import audit


def _member(db: Session, company_id: uuid.UUID, user_id: uuid.UUID) -> Users:
    member = db.query(Users).filter(Users.id == user_id, Users.company_id == company_id).first()
    if member is None:
        raise NotFoundError("Member not found")
    return member


class TeamService:

    @staticmethod
    def own_company_id(actor: Users) -> uuid.UUID:
        """The company behind /companies/me routes. Admins have none: they use /admin/companies/{id}."""
        if actor.company_id is None:
            raise ForbiddenError(
                "This account isn't on a company's staff; admins manage teams under /admin/companies/{id}",
                code="no_company",
            )
        return actor.company_id

    @staticmethod
    def list_members(db: Session, actor: Users, company_id: uuid.UUID) -> list[Users]:
        """Every account on the company, removed (deactivated) ones included, oldest first."""
        authorize(actor, Permission.members_manage, company_id)
        return (
            db.query(Users)
            .filter(Users.company_id == company_id)
            .order_by(Users.created_at, Users.id)
            .all()
        )

    @staticmethod
    def change_role(db: Session, actor: Users, company_id: uuid.UUID, user_id: uuid.UUID,
                    company_role: CompanyRole) -> Users:
        """Change a member's company role and end their sessions; the last-owner rule applies."""
        authorize(actor, Permission.members_manage, company_id)
        member = _member(db, company_id, user_id)
        if member.company_role == company_role:
            return member
        ensure_owner_remains(db, member, stays_owner=company_role == CompanyRole.owner, stays_member=True)
        audit.record(db, actor, AuditAction.member_role_changed, AuditTarget.user, member.id, company_id=company_id,
                     changes=audit.diff({"company_role": member.company_role}, {"company_role": company_role}))
        member.company_role = company_role
        revoke_sessions(db, member.id)
        db.commit()
        db.refresh(member)
        return member

    @staticmethod
    def remove(db: Session, actor: Users, company_id: uuid.UUID, user_id: uuid.UUID) -> Users:
        """Deactivate a member's account and end their sessions; the last-owner rule applies.

        The account stays (deactivated, still on the company): it was created as a staff account
        and its email stays taken. An admin can reactivate it."""
        authorize(actor, Permission.members_manage, company_id)
        member = _member(db, company_id, user_id)
        if not member.is_active:
            return member
        ensure_owner_remains(db, member, stays_owner=False, stays_member=False)
        audit.record(db, actor, AuditAction.member_removed, AuditTarget.user, member.id, company_id=company_id,
                     changes=audit.diff({"is_active": True}, {"is_active": False}))
        member.is_active = False
        revoke_sessions(db, member.id)
        db.commit()
        db.refresh(member)
        return member

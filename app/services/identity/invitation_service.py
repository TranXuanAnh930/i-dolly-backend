"""Email invitations to join a company (plans/rbac-redesign.md §3.7)."""

import html
import secrets
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.authz import Permission, authorize
from app.config.settings import settings
from app.db.models.identity import CompanyInvitation, Users
from app.db.models.talent import ManagementCompany
from app.exception.common import BadRequestError, ConflictError, NotFoundError
from app.schema.identity import CompanyRole, InvitationPreview, UserRole
from app.schema.shared import AuditAction, AuditTarget
from app.services.identity.membership import lock_company
from app.services.shared import audit
from app.utils.email_dispatch import dispatch_email
from app.utils.email_templates import EmailTemplate
from app.utils.hashing import hash_password, hash_token

INVALID = "This invitation link is invalid or has expired"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _invalid() -> BadRequestError:
    return BadRequestError(INVALID, code="invitation_invalid")


def _pending_conflict() -> ConflictError:
    return ConflictError("This email already has a pending invitation; resend it instead", code="invitation_pending")


def _lock_for_inviting(db: Session, actor: Users, company_id: uuid.UUID) -> ManagementCompany:
    """Lock the company row, then check again that it's active and that the actor may still invite.
    The last-owner rule takes the same lock, so an owner leaving and an invitation being sent are
    ordered and the later one sees the earlier. Callers lock any invitation row first, the order
    `accept` uses."""
    company = lock_company(db, company_id)
    if not company.is_active:
        raise ConflictError("This company is deactivated", code="company_inactive")
    db.refresh(actor)
    authorize(actor, Permission.members_manage, company_id)
    return company


def _issue(db: Session, company_id: uuid.UUID, email: str, company_role: CompanyRole,
           invited_by: uuid.UUID) -> tuple[CompanyInvitation, str]:
    """Add a pending invitation with a fresh token; the token itself is only returned, for the email."""
    token = secrets.token_urlsafe(32)
    invitation = CompanyInvitation(
        id=uuid.uuid4(),  # set now: the audit event refers to it before the flush
        company_id=company_id,
        email=email,
        company_role=company_role,
        token_hash=hash_token(token),
        invited_by=invited_by,
        expires_at=_now() + timedelta(days=settings.INVITATION_EXPIRE_DAYS),
    )
    db.add(invitation)
    return invitation, token


def _send(company: ManagementCompany, invitation: CompanyInvitation, token: str) -> None:
    link = f"{settings.FRONTEND_BASE_URL}/invite/accept?token={token}"
    body = EmailTemplate.COMPANY_INVITATION.render(
        email=invitation.email,
        company=html.escape(company.name),
        role=invitation.company_role.value,
        link=link,
        days=settings.INVITATION_EXPIRE_DAYS,
    )
    dispatch_email(invitation.email, EmailTemplate.COMPANY_INVITATION.subject, body)


def _record_status(db: Session, actor: Users, action: AuditAction, invitation: CompanyInvitation, status: str) -> None:
    audit.record(db, actor, action, AuditTarget.invitation, invitation.id, company_id=invitation.company_id,
                 changes=audit.diff({"status": "pending"}, {"status": status}))


def _commit_issued(db: Session) -> None:
    """Commit a new invitation; the partial unique index refuses a second pending one for the same
    email that a concurrent request added."""
    try:
        db.commit()
    except IntegrityError as e:
        db.rollback()
        raise _pending_conflict() from e


def _lock_pending(db: Session, company_id: uuid.UUID, invitation_id: uuid.UUID) -> CompanyInvitation:
    invitation = (
        db.query(CompanyInvitation)
        .filter(
            CompanyInvitation.id == invitation_id,
            CompanyInvitation.company_id == company_id,
            CompanyInvitation.accepted_at.is_(None),
            CompanyInvitation.revoked_at.is_(None),
        )
        .with_for_update()
        .populate_existing()
        .first()
    )
    if invitation is None:
        raise NotFoundError("Invitation not found")
    return invitation


def _usable(db: Session, token: str, *, lock: bool) -> CompanyInvitation:
    """The pending, unexpired invitation for `token`, of an active company; else 400
    `invitation_invalid` (one answer for every case, so a token reveals nothing)."""
    query = db.query(CompanyInvitation).filter(CompanyInvitation.token_hash == hash_token(token))
    if lock:
        query = query.with_for_update().populate_existing()
    invitation = query.first()
    if invitation is None or not invitation.is_pending or invitation.is_expired:
        raise _invalid()
    return invitation


class InvitationService:

    @staticmethod
    def invite(db: Session, actor: Users, company_id: uuid.UUID, email: str,
               company_role: CompanyRole) -> CompanyInvitation:
        """Invite `email` to the company. The same whether or not the email has an account, so
        this can't be used to find registered emails; accepting is what checks."""
        authorize(actor, Permission.members_manage, company_id)
        email = email.strip().lower()
        existing = (
            db.query(CompanyInvitation)
            .filter(
                CompanyInvitation.company_id == company_id,
                CompanyInvitation.email == email,
                CompanyInvitation.accepted_at.is_(None),
                CompanyInvitation.revoked_at.is_(None),
            )
            .with_for_update()
            .first()
        )
        company = _lock_for_inviting(db, actor, company_id)
        if existing is not None:
            if not existing.is_expired:
                raise _pending_conflict()
            # An expired invitation would hold the (company, email) slot forever.
            existing.revoked_at = _now()
            _record_status(db, actor, AuditAction.invitation_revoked, existing, "revoked")
            db.flush()
        invitation, token = _issue(db, company_id, email, company_role, actor.id)
        audit.record(db, actor, AuditAction.invitation_sent, AuditTarget.invitation, invitation.id, company_id=company_id,
                     changes=audit.diff({}, {"email": email, "company_role": company_role}))
        _commit_issued(db)
        db.refresh(invitation)
        _send(company, invitation, token)
        return invitation

    @staticmethod
    def list_pending(db: Session, actor: Users, company_id: uuid.UUID) -> list[CompanyInvitation]:
        """Invitations not yet accepted or revoked, newest first; expired ones included."""
        authorize(actor, Permission.members_manage, company_id)
        if db.get(ManagementCompany, company_id) is None:
            raise NotFoundError("Management company not found")
        return (
            db.query(CompanyInvitation)
            .filter(
                CompanyInvitation.company_id == company_id,
                CompanyInvitation.accepted_at.is_(None),
                CompanyInvitation.revoked_at.is_(None),
            )
            .order_by(CompanyInvitation.created_at.desc(), CompanyInvitation.id)
            .all()
        )

    @staticmethod
    def resend(db: Session, actor: Users, company_id: uuid.UUID, invitation_id: uuid.UUID) -> CompanyInvitation:
        """Revoke the invitation and send a new one (new token, new expiry) to the same email."""
        authorize(actor, Permission.members_manage, company_id)
        old = _lock_pending(db, company_id, invitation_id)
        company = _lock_for_inviting(db, actor, company_id)
        old.revoked_at = _now()
        db.flush()  # frees the (company, email) pending slot for the new row
        invitation, token = _issue(db, company_id, old.email, old.company_role, actor.id)
        audit.record(db, actor, AuditAction.invitation_resent, AuditTarget.invitation, invitation.id, company_id=company_id,
                     changes=audit.diff({"invitation_id": old.id}, {"invitation_id": invitation.id}))
        _commit_issued(db)
        db.refresh(invitation)
        _send(company, invitation, token)
        return invitation

    @staticmethod
    def revoke(db: Session, actor: Users, company_id: uuid.UUID, invitation_id: uuid.UUID) -> None:
        authorize(actor, Permission.members_manage, company_id)
        invitation = _lock_pending(db, company_id, invitation_id)
        invitation.revoked_at = _now()
        _record_status(db, actor, AuditAction.invitation_revoked, invitation, "revoked")
        db.commit()

    @staticmethod
    def preview(db: Session, token: str) -> InvitationPreview:
        invitation = _usable(db, token, lock=False)
        if not invitation.company.is_active:
            raise _invalid()
        return InvitationPreview(
            company_name=invitation.company.name,
            email=invitation.email,
            company_role=invitation.company_role,
            expires_at=invitation.expires_at,
        )

    @staticmethod
    def accept(db: Session, token: str, name: str, password: str) -> Users:
        """Create the invitee's manager account, already verified (the link proved the address).

        The invitation row is locked, so the same token can't be accepted twice, and then the
        company row, so the last-owner rule (membership.ensure_owner_remains) sees this member or
        this invitation, never neither. (The new user's foreign key check takes a KEY SHARE lock
        on the company row that would order the two as well; the explicit lock doesn't rely on it.)"""
        invitation = _usable(db, token, lock=True)
        company = lock_company(db, invitation.company_id)
        if not company.is_active:
            raise _invalid()
        if db.query(Users.id).filter(func.lower(Users.email) == invitation.email).first():
            raise ConflictError("An account with this email already exists", code="email_in_use")
        user = Users(
            id=uuid.uuid4(),  # set now: the audit event's actor
            name=name,
            email=invitation.email,
            hashed_password=hash_password(password),
            role=UserRole.manager,
            company_id=invitation.company_id,
            company_role=invitation.company_role,
            is_verified=True,
        )
        db.add(user)
        invitation.accepted_at = _now()
        _record_status(db, user, AuditAction.invitation_accepted, invitation, "accepted")
        try:
            db.commit()
        except IntegrityError as e:
            db.rollback()
            raise ConflictError("An account with this email already exists", code="email_in_use") from e
        db.refresh(user)
        return user

"""Rules every change to a company's staff follows (plans/rbac-redesign.md §3.6): ending a user's
sessions, and the last-owner rule."""

import uuid
from datetime import datetime, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.db.models.identity import CompanyInvitation, RefreshToken, Users
from app.db.models.talent import ManagementCompany
from app.exception.common import ConflictError, NotFoundError
from app.schema.identity import CompanyRole


def revoke_sessions(db: Session, user_id: uuid.UUID) -> None:
    """Revoke every refresh token of the user; the caller commits. Access tokens need nothing:
    the user is re-read on every request."""
    db.query(RefreshToken).filter(
        RefreshToken.user_id == user_id,
        RefreshToken.revoked.is_(False),
    ).update({"revoked": True})


def lock_company(db: Session, company_id: uuid.UUID) -> ManagementCompany:
    """SELECT … FOR UPDATE on the company row, held until the caller commits."""
    company = db.get(ManagementCompany, company_id, with_for_update=True)
    if company is None:
        raise NotFoundError("Management company not found")
    return company


def ensure_owner_remains(db: Session, user: Users, *, stays_owner: bool, stays_member: bool) -> None:
    """Refuse (409 `last_owner`) a change that takes away a company's last active owner while
    the company still has someone in it: other active members, a live invitation, or `user`
    themselves when they stay on as a non-owner. A company that never had an owner is unaffected.

    Call before changing `user`. Takes the company row lock first, so concurrent changes (two
    owners demoting each other, an invitation being accepted) are counted one after another."""
    if user.company_id is None or stays_owner:
        return
    company_id = user.company_id
    lock_company(db, company_id)

    active_owners = db.query(Users.id).filter(
        Users.company_id == company_id,
        Users.is_active.is_(True),
        Users.company_role == CompanyRole.owner,
    ).all()
    if [row.id for row in active_owners] != [user.id]:
        return  # not an active owner, or not the only one

    other_members = db.query(func.count(Users.id)).filter(
        Users.company_id == company_id,
        Users.is_active.is_(True),
        Users.id != user.id,
    ).scalar()
    live_invitations = db.query(func.count(CompanyInvitation.id)).filter(
        CompanyInvitation.company_id == company_id,
        CompanyInvitation.accepted_at.is_(None),
        CompanyInvitation.revoked_at.is_(None),
        CompanyInvitation.expires_at > datetime.now(timezone.utc),
    ).scalar()
    if stays_member or other_members or live_invitations:
        raise ConflictError(
            "This is the company's last owner: name another owner first "
            "(or revoke its pending invitations, if nobody else is left)",
            code="last_owner",
        )

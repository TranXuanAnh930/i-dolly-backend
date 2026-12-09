import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.authz import Permission
from app.authz.deps import require
from app.cache.rate_limit import rate_limit, user_key
from app.db.models.identity import CompanyInvitation, Users
from app.deps.db import get_db
from app.exception.common import ServiceError
from app.schema.common import MessageResponse
from app.schema.identity import (
    AdminUsersPage,
    AdminUserUpdate,
    InvitationCreate,
    InvitationRead,
    UserOut,
    UserRole,
)
from app.services.identity.admin_user_service import AdminUserService
from app.services.identity.invitation_service import InvitationService

router = APIRouter(prefix="/admin", tags=["Admin Users"])

platform_users = require(Permission.platform_users)


@router.get("/users", response_model=AdminUsersPage)
def list_users(
    q: str | None = Query(None, max_length=100, description="Part of the name or email, any case"),
    role: UserRole | None = None,
    company_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    current_user: Users = Depends(platform_users),
    _: None = Depends(rate_limit(60, 60, user_key)),
    db: Session = Depends(get_db),
) -> AdminUsersPage:
    count, users = AdminUserService.list_users(db, q=q, role=role, company_id=company_id, page=page, limit=limit)
    return AdminUsersPage(page=page, limit=limit, count=count, data=[UserOut.model_validate(u, from_attributes=True) for u in users])


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: uuid.UUID, payload: AdminUserUpdate, current_user: Users = Depends(platform_users),
                _: None = Depends(rate_limit(20, 60, user_key)), db: Session = Depends(get_db)) -> Users:
    try:
        return AdminUserService.update_user(db, current_user, user_id, payload)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


# How a company gets its first owner, and how an admin manages any company's invitations.

@router.post("/companies/{company_id}/invitations", response_model=InvitationRead, status_code=201)
def invite(company_id: uuid.UUID, payload: InvitationCreate, current_user: Users = Depends(platform_users),
           _: None = Depends(rate_limit(20, 60, user_key)), db: Session = Depends(get_db)) -> CompanyInvitation:
    try:
        return InvitationService.invite(db, current_user, company_id, payload.email, payload.company_role)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


@router.get("/companies/{company_id}/invitations", response_model=list[InvitationRead])
def list_invitations(company_id: uuid.UUID, current_user: Users = Depends(platform_users),
                     _: None = Depends(rate_limit(60, 60, user_key)),
                     db: Session = Depends(get_db)) -> list[CompanyInvitation]:
    try:
        return InvitationService.list_pending(db, current_user, company_id)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


@router.post("/companies/{company_id}/invitations/{invitation_id}/resend", response_model=InvitationRead)
def resend_invitation(company_id: uuid.UUID, invitation_id: uuid.UUID, current_user: Users = Depends(platform_users),
                      _: None = Depends(rate_limit(20, 60, user_key)),
                      db: Session = Depends(get_db)) -> CompanyInvitation:
    try:
        return InvitationService.resend(db, current_user, company_id, invitation_id)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


@router.delete("/companies/{company_id}/invitations/{invitation_id}", response_model=MessageResponse)
def revoke_invitation(company_id: uuid.UUID, invitation_id: uuid.UUID, current_user: Users = Depends(platform_users),
                      _: None = Depends(rate_limit(20, 60, user_key)),
                      db: Session = Depends(get_db)) -> MessageResponse:
    try:
        InvitationService.revoke(db, current_user, company_id, invitation_id)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    return MessageResponse(msg="Invitation revoked")

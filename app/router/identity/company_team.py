import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.authz import Permission
from app.authz.deps import require
from app.cache.rate_limit import rate_limit, user_key
from app.db.models.identity import CompanyInvitation, Users
from app.deps.db import get_db
from app.exception.common import ServiceError
from app.schema.common import MessageResponse
from app.schema.identity import InvitationCreate, InvitationRead, MemberRead, MemberUpdate
from app.services.identity.invitation_service import InvitationService
from app.services.identity.team_service import TeamService

# An owner's own company; admins use /admin/companies/{id} (403 `no_company` here).
router = APIRouter(prefix="/companies/me", tags=["Company Team"])

members_manage = require(Permission.members_manage)


@router.post("/invitations", response_model=InvitationRead, status_code=201)
def invite(payload: InvitationCreate, current_user: Users = Depends(members_manage),
           _: None = Depends(rate_limit(20, 60, user_key)), db: Session = Depends(get_db)) -> CompanyInvitation:
    try:
        company_id = TeamService.own_company_id(current_user)
        return InvitationService.invite(db, current_user, company_id, payload.email, payload.company_role)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


@router.get("/invitations", response_model=list[InvitationRead])
def list_invitations(current_user: Users = Depends(members_manage),
                     _: None = Depends(rate_limit(60, 60, user_key)),
                     db: Session = Depends(get_db)) -> list[CompanyInvitation]:
    try:
        return InvitationService.list_pending(db, current_user, TeamService.own_company_id(current_user))
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


@router.post("/invitations/{invitation_id}/resend", response_model=InvitationRead)
def resend_invitation(invitation_id: uuid.UUID, current_user: Users = Depends(members_manage),
                      _: None = Depends(rate_limit(20, 60, user_key)),
                      db: Session = Depends(get_db)) -> CompanyInvitation:
    try:
        return InvitationService.resend(db, current_user, TeamService.own_company_id(current_user), invitation_id)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


@router.delete("/invitations/{invitation_id}", response_model=MessageResponse)
def revoke_invitation(invitation_id: uuid.UUID, current_user: Users = Depends(members_manage),
                      _: None = Depends(rate_limit(20, 60, user_key)),
                      db: Session = Depends(get_db)) -> MessageResponse:
    try:
        InvitationService.revoke(db, current_user, TeamService.own_company_id(current_user), invitation_id)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    return MessageResponse(msg="Invitation revoked")


@router.get("/members", response_model=list[MemberRead])
def list_members(current_user: Users = Depends(members_manage),
                 _: None = Depends(rate_limit(60, 60, user_key)), db: Session = Depends(get_db)) -> list[Users]:
    try:
        return TeamService.list_members(db, current_user, TeamService.own_company_id(current_user))
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


@router.patch("/members/{user_id}", response_model=MemberRead)
def change_member_role(user_id: uuid.UUID, payload: MemberUpdate, current_user: Users = Depends(members_manage),
                       _: None = Depends(rate_limit(20, 60, user_key)), db: Session = Depends(get_db)) -> Users:
    try:
        company_id = TeamService.own_company_id(current_user)
        return TeamService.change_role(db, current_user, company_id, user_id, payload.company_role)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


@router.delete("/members/{user_id}", response_model=MemberRead)
def remove_member(user_id: uuid.UUID, current_user: Users = Depends(members_manage),
                  _: None = Depends(rate_limit(20, 60, user_key)), db: Session = Depends(get_db)) -> Users:
    """Deactivates the account and ends its sessions; it stays listed as inactive."""
    try:
        return TeamService.remove(db, current_user, TeamService.own_company_id(current_user), user_id)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e

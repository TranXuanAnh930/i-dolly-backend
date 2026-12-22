from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.cache.rate_limit import ip_key, rate_limit
from app.db.models.identity import Users
from app.deps.db import get_db
from app.exception.common import ServiceError
from app.schema.identity import InvitationAccept, InvitationPreview, UserOut
from app.services.identity.invitation_service import InvitationService

# Public: the token in the invitation email is the credential.
router = APIRouter(prefix="/invitations", tags=["Invitations"])


@router.get("/preview", response_model=InvitationPreview)
def preview_invitation(token: str = Query(..., min_length=1, max_length=200),
                       _: None = Depends(rate_limit(30, 60, ip_key)),
                       db: Session = Depends(get_db)) -> InvitationPreview:
    try:
        return InvitationService.preview(db, token)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


@router.post("/accept", response_model=UserOut, status_code=201)
def accept_invitation(payload: InvitationAccept, _: None = Depends(rate_limit(10, 60, ip_key)),
                      db: Session = Depends(get_db)) -> Users:
    """Creates the invitee's account (verified, on the company with the invited role); they then
    log in with POST /account/login."""
    try:
        return InvitationService.accept(db, payload.token, payload.name, payload.password)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e

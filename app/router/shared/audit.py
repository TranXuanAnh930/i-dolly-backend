import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.authz import Permission
from app.authz.deps import require
from app.cache.rate_limit import rate_limit, user_key
from app.db.models.identity import Users
from app.deps.db import get_db
from app.exception.common import ServiceError
from app.schema.shared import AuditAction, AuditPage, AuditTarget
from app.services.identity.team_service import TeamService
from app.services.shared.audit import AuditService

router = APIRouter(tags=["Audit"])


@router.get("/admin/audit", response_model=AuditPage)
def platform_audit(
    company_id: uuid.UUID | None = None,
    action: AuditAction | None = None,
    target_type: AuditTarget | None = None,
    target_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    current_user: Users = Depends(require(Permission.platform_users)),
    _: None = Depends(rate_limit(60, 60, user_key)),
    db: Session = Depends(get_db),
) -> AuditPage:
    try:
        return AuditService.platform_page(db, current_user, company_id=company_id, action=action,
                                          target_type=target_type, target_id=target_id, actor_id=actor_id,
                                          page=page, limit=limit)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e


@router.get("/companies/me/audit", response_model=AuditPage)
def company_audit(
    action: AuditAction | None = None,
    target_type: AuditTarget | None = None,
    target_id: uuid.UUID | None = None,
    actor_id: uuid.UUID | None = None,
    page: int = Query(1, ge=1),
    limit: int = Query(20, ge=1, le=100),
    current_user: Users = Depends(require(Permission.audit_read)),
    _: None = Depends(rate_limit(60, 60, user_key)),
    db: Session = Depends(get_db),
) -> AuditPage:
    """The caller's own company; admins get 403 `no_company` and use /admin/audit."""
    try:
        company_id = TeamService.own_company_id(current_user)
        return AuditService.company_page(db, current_user, company_id, action=action, target_type=target_type,
                                         target_id=target_id, actor_id=actor_id, page=page, limit=limit)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e

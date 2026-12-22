import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.authz import Permission
from app.authz.deps import require
from app.cache.cache_service import CacheService
from app.cache.rate_limit import ip_key, rate_limit
from app.db.models.identity import Users
from app.db.models.talent import ManagementCompany
from app.deps.db import get_db
from app.exception.common import ServiceError
from app.schema.common import MessageResponse
from app.schema.talent import ManagementCompanyBase, ManagementCompanyCreate, ManagementCompanyRead
from app.services.talent.management_company_service import ManagementCompanyService

# Admin-only: managers belong to a company and can't manage company records themselves.
router = APIRouter(prefix="/management_companies", tags=["Management Companies"])

@router.post("/add", response_model=ManagementCompanyRead)
def add_new_company(company: ManagementCompanyCreate, current_user: Users = Depends(require(Permission.platform_companies)), db: Session = Depends(get_db)) -> ManagementCompany:
    db_company = ManagementCompanyService.add_company(db, company, current_user)
    CacheService.delete_cached_management_companies()
    return db_company

@router.get("/all", response_model=List[ManagementCompanyRead])
def list_companies(_: None = Depends(rate_limit(10, 60, ip_key)), db: Session = Depends(get_db)) -> list[ManagementCompany]:
    result = CacheService.get_cached_management_companies(db)
    return result

# Not used by the frontend.
@router.get("/{id}", response_model=ManagementCompanyRead)
def get_company_by_id(id: uuid.UUID, db: Session = Depends(get_db)) -> ManagementCompany:
    company = ManagementCompanyService.get_company(db, id)
    if not company:
        raise HTTPException(status_code=404, detail="Management company not found")
    return company

@router.put("/update/{id}", response_model=ManagementCompanyRead)
def update_existing_company(id: uuid.UUID, data: ManagementCompanyBase, current_user: Users = Depends(require(Permission.platform_companies)), db: Session = Depends(get_db)) -> ManagementCompany:
    try:
        db_company = ManagementCompanyService.update_company(db, id, data, current_user)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    CacheService.delete_cached_management_companies()
    return db_company

# Deactivating refuses the company's managers on every staff route; public pages are unchanged.
@router.patch("/deactivate/{id}", response_model=ManagementCompanyRead)
def deactivate_company(id: uuid.UUID, current_user: Users = Depends(require(Permission.platform_companies)), db: Session = Depends(get_db)) -> ManagementCompany:
    try:
        db_company = ManagementCompanyService.set_company_active(db, id, is_active=False, actor=current_user)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    CacheService.delete_cached_management_companies()
    return db_company

@router.patch("/activate/{id}", response_model=ManagementCompanyRead)
def activate_company(id: uuid.UUID, current_user: Users = Depends(require(Permission.platform_companies)), db: Session = Depends(get_db)) -> ManagementCompany:
    try:
        db_company = ManagementCompanyService.set_company_active(db, id, is_active=True, actor=current_user)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    CacheService.delete_cached_management_companies()
    return db_company

@router.delete("/delete/{id}", response_model=MessageResponse)
def delete_existing_company(id: uuid.UUID, current_user: Users = Depends(require(Permission.platform_companies)), db: Session = Depends(get_db)) -> MessageResponse:
    try:
        result = ManagementCompanyService.delete_company(db, id, current_user)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    if not result:
        raise HTTPException(status_code=404, detail="Management company not found")
    CacheService.delete_cached_management_companies()
    return MessageResponse(msg="Management company deleted successfully")

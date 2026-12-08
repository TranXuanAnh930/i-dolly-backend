import uuid
from typing import List

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.authz import Permission
from app.authz.deps import require
from app.cache.cache_service import CacheService
from app.cache.rate_limit import ip_key, rate_limit
from app.db.models.events import Venue
from app.db.models.identity import Users
from app.deps.db import get_db
from app.exception.common import ServiceError
from app.schema.common import MessageResponse
from app.schema.events import VenueCreate, VenueRead, VenueUpdate
from app.services.events.venue_service import VenueService

# Admin-only: venues are shared across companies.
router = APIRouter(prefix="/venues", tags=["Venues"])

# Not used by the frontend (nor is the rest of this router).
@router.post("/add", response_model=VenueRead)
def add_new_venue(venue: VenueCreate, current_user: Users = Depends(require(Permission.platform_catalog)), db: Session = Depends(get_db)) -> Venue:
    result = VenueService.add_venue(db, venue)
    CacheService.delete_cached_venues()
    return result

# Not used by the frontend.
@router.get("/all", response_model=List[VenueRead])
def list_venues(_: None = Depends(rate_limit(10, 60, ip_key)), db: Session = Depends(get_db)) -> list[Venue]:
    result = CacheService.get_cached_venues(db)
    return result

# Not used by the frontend.
@router.get("/{id}", response_model=VenueRead)
def get_venue_by_id(id: uuid.UUID, db: Session = Depends(get_db)) -> Venue:
    venue = VenueService.get_venue(db, id)
    if not venue:
        raise HTTPException(status_code=404, detail="Venue not found")
    return venue

# Not used by the frontend.
@router.put("/update/{id}", response_model=VenueRead)
def update_existing_venue(id: uuid.UUID, data: VenueUpdate, current_user: Users = Depends(require(Permission.platform_catalog)), db: Session = Depends(get_db)) -> Venue:
    try:
        db_venue = VenueService.update_venue(db, id, data)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    CacheService.delete_cached_venues()
    return db_venue

# Not used by the frontend.
@router.delete("/delete/{id}", response_model=MessageResponse)
def delete_existing_venue(id: uuid.UUID, current_user: Users = Depends(require(Permission.platform_catalog)), db: Session = Depends(get_db)) -> MessageResponse:
    result = VenueService.delete_venue(db, id)
    if not result:
        raise HTTPException(status_code=404, detail="Venue not found")
    CacheService.delete_cached_venues()
    return MessageResponse(msg="Venue deleted successfully")

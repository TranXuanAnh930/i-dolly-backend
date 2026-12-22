import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.authz import Permission
from app.authz.deps import require
from app.cache.rate_limit import rate_limit, user_key
from app.db.models.identity import Users
from app.deps.db import get_db
from app.exception.common import ServiceError
from app.schema.analytics import ConcertAnalyticsRead
from app.services.analytics.report_service import AnalyticsReportService

router = APIRouter(prefix="/analytics", tags=["Analytics"])


# Sales and lottery funnel for one concert, from the analytics facts (refreshed by the ETL task).
@router.get("/concerts/{concert_id}", response_model=ConcertAnalyticsRead)
def get_concert_analytics(
    concert_id: uuid.UUID,
    current_user: Users = Depends(require(Permission.console_read)),
    _: None = Depends(rate_limit(30, 60, user_key)),
    db: Session = Depends(get_db),
) -> ConcertAnalyticsRead:
    try:
        return AnalyticsReportService.concert_report(db, concert_id, current_user)
    except ServiceError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e

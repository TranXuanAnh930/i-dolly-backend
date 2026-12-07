import logging

# Registers every model with SQLAlchemy; this worker doesn't import the routers that normally do.
import app.db.base  # noqa: F401
from app.celery_app import celery_app
from app.db.session import session
from app.services.analytics.etl import AnalyticsEtl

logger = logging.getLogger(__name__)


@celery_app.task(name="app.tasks.analytics.run_etl")
def run_etl() -> int:
    db = session()
    try:
        return AnalyticsEtl.run(db)
    finally:
        db.close()

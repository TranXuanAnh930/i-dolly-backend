from sqlalchemy import BigInteger, Column, DateTime, Identity, String, func
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.base_class import Base


class DomainEvent(Base):
    """The analytics outbox: one row per business event, written in the same transaction as the
    change (app/services/analytics/domain_events.py) and applied to the facts by the ETL."""

    __tablename__ = "domain_events"

    id = Column(BigInteger, Identity(), primary_key=True)
    event_type = Column(String(64), nullable=False)
    aggregate_id = Column(UUID(as_uuid=True), nullable=False)
    payload = Column(JSONB, nullable=False)
    occurred_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    processed_at = Column(DateTime(timezone=True), nullable=True)

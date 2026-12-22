import uuid

from sqlalchemy import BigInteger, Column, DateTime, Identity, Index, String, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.base_class import Base


class AuditEvent(Base):
    """One authorization-relevant change, written in the same transaction as the change
    (app/services/shared/audit.py). No foreign keys: the log outlives what it points at."""

    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_company_occurred", "company_id", text("occurred_at DESC")),
        Index("ix_audit_events_occurred", text("occurred_at DESC")),
        Index("ix_audit_events_target", "target_type", "target_id"),
    )

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    occurred_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    # Write order: events of one transaction share occurred_at (now() is the transaction's start).
    seq = Column(BigInteger, Identity(), nullable=False)
    actor_id = Column(UUID(as_uuid=True), nullable=True)  # None: the system
    action = Column(String(64), nullable=False)
    company_id = Column(UUID(as_uuid=True), nullable=True)  # None: platform-wide
    target_type = Column(String(32), nullable=False)
    target_id = Column(UUID(as_uuid=True), nullable=False)
    # {"field": {"before": ..., "after": ...}} for the changed fields only.
    changes = Column(JSONB, nullable=True)

"""The audit log (plans/rbac-redesign.md §3.8): who changed what about access and money.

`record` adds an event to the caller's session and never commits, so the event commits with the
change or not at all. Authorization-relevant actions only, not every edit. `AuditService` reads
it: admins every event, owners their company's. Events are kept AUDIT_RETENTION_DAYS (90)."""

import uuid
from collections.abc import Mapping
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from enum import Enum

from sqlalchemy.orm import Session

from app.authz import Permission, authorize
from app.config.settings import settings
from app.db.models.identity import Users
from app.db.models.shared import AuditEvent
from app.schema.shared.audit import AuditAction, AuditEventRead, AuditPage, AuditTarget


def _plain(value: object) -> object:
    """A JSON-ready form of a column value."""
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def diff(before: Mapping[str, object], after: Mapping[str, object]) -> dict[str, dict[str, object]]:
    """The changed fields only, as {"field": {"before": ..., "after": ...}}. A field missing on one
    side is None there: a creation has no "before", a deletion no "after"."""
    changes = {}
    for field in dict.fromkeys([*before, *after]):
        old, new = _plain(before.get(field)), _plain(after.get(field))
        if old != new:
            changes[field] = {"before": old, "after": new}
    return changes


def record(db: Session, actor: Users | None, action: AuditAction, target_type: AuditTarget,
           target_id: uuid.UUID, *, company_id: uuid.UUID | None,
           changes: dict[str, dict[str, object]] | None = None) -> AuditEvent:
    """Add an event to the session; the caller commits it with the change. `actor` None means the
    system; `company_id` None means a platform-wide change only admins read."""
    event = AuditEvent(
        actor_id=actor.id if actor is not None else None,
        action=action.value,
        company_id=company_id,
        target_type=target_type.value,
        target_id=target_id,
        changes=changes or None,
    )
    db.add(event)
    return event


def _page(db: Session, filters: list, page: int, limit: int) -> AuditPage:
    query = (
        db.query(AuditEvent, Users.name)
        .outerjoin(Users, Users.id == AuditEvent.actor_id)
        .filter(*filters)
    )
    count = query.order_by(None).count()
    rows = query.order_by(AuditEvent.occurred_at.desc(), AuditEvent.seq.desc()).offset((page - 1) * limit).limit(limit).all()
    data = [
        AuditEventRead(
            id=event.id, occurred_at=event.occurred_at, actor_id=event.actor_id, actor_name=actor_name,
            action=event.action, company_id=event.company_id, target_type=event.target_type,
            target_id=event.target_id, changes=event.changes,
        )
        for event, actor_name in rows
    ]
    return AuditPage(page=page, limit=limit, count=count, data=data)


def _filters(action: AuditAction | None, target_type: AuditTarget | None, target_id: uuid.UUID | None,
             actor_id: uuid.UUID | None) -> list:
    filters = []
    if action is not None:
        filters.append(AuditEvent.action == action.value)
    if target_type is not None:
        filters.append(AuditEvent.target_type == target_type.value)
    if target_id is not None:
        filters.append(AuditEvent.target_id == target_id)
    if actor_id is not None:
        filters.append(AuditEvent.actor_id == actor_id)
    return filters


class AuditService:
    """Reads, newest first, filtered by every argument given."""

    @staticmethod
    def platform_page(db: Session, actor: Users, *, company_id: uuid.UUID | None = None,
                      action: AuditAction | None = None, target_type: AuditTarget | None = None,
                      target_id: uuid.UUID | None = None, actor_id: uuid.UUID | None = None,
                      page: int = 1, limit: int = 20) -> AuditPage:
        """Every company's events and the platform-wide ones (admins)."""
        authorize(actor, Permission.platform_users, None)
        filters = _filters(action, target_type, target_id, actor_id)
        if company_id is not None:
            filters.append(AuditEvent.company_id == company_id)
        return _page(db, filters, page, limit)

    @staticmethod
    def company_page(db: Session, actor: Users, company_id: uuid.UUID, *, action: AuditAction | None = None,
                     target_type: AuditTarget | None = None, target_id: uuid.UUID | None = None,
                     actor_id: uuid.UUID | None = None, page: int = 1, limit: int = 20) -> AuditPage:
        """One company's events (its owners), including those an admin made."""
        authorize(actor, Permission.audit_read, company_id)
        filters = [AuditEvent.company_id == company_id, *_filters(action, target_type, target_id, actor_id)]
        return _page(db, filters, page, limit)

    @staticmethod
    def prune(db: Session, now: datetime | None = None) -> int:
        """Delete the events older than AUDIT_RETENTION_DAYS and commit; returns how many."""
        cutoff = (now or datetime.now(timezone.utc)) - timedelta(days=settings.AUDIT_RETENTION_DAYS)
        deleted = db.query(AuditEvent).filter(AuditEvent.occurred_at < cutoff).delete(synchronize_session=False)
        db.commit()
        return deleted

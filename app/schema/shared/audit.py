"""The audit log's actions, targets and read shapes (plans/rbac-redesign.md §3.8)."""

import uuid
from datetime import datetime
from enum import Enum

from app.schema.base import ApiModel


class AuditAction(str, Enum):
    invitation_sent = "invitation.sent"
    invitation_resent = "invitation.resent"
    invitation_revoked = "invitation.revoked"
    invitation_accepted = "invitation.accepted"  # the actor is the account it created
    member_role_changed = "member.role_changed"
    member_removed = "member.removed"
    user_created = "user.created"
    user_role_changed = "user.role_changed"  # account type: admin / manager / fan
    user_deactivated = "user.deactivated"
    user_reactivated = "user.reactivated"
    user_deleted = "user.deleted"
    company_created = "company.created"
    company_updated = "company.updated"
    company_deactivated = "company.deactivated"
    company_reactivated = "company.reactivated"
    company_deleted = "company.deleted"
    ticket_type_price_changed = "ticket_type.price_changed"
    lottery_drawn = "lottery.drawn"
    order_status_overridden = "order.status_overridden"
    ticket_created = "ticket.created"
    ticket_updated = "ticket.updated"
    ticket_deleted = "ticket.deleted"


class AuditTarget(str, Enum):
    user = "user"
    invitation = "invitation"
    company = "company"
    ticket_type = "ticket_type"
    concert = "concert"
    order = "order"
    ticket = "ticket"


class AuditEventRead(ApiModel):
    id: uuid.UUID
    occurred_at: datetime
    actor_id: uuid.UUID | None
    actor_name: str | None  # None: the system, or an account deleted since
    action: str
    company_id: uuid.UUID | None
    target_type: str
    target_id: uuid.UUID
    changes: dict | None


class AuditPage(ApiModel):
    page: int
    limit: int
    count: int
    data: list[AuditEventRead]

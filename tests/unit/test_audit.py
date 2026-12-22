import uuid
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock

from app.db.models.shared import AuditEvent
from app.schema.identity import CompanyRole
from app.schema.shared import AuditAction, AuditTarget
from app.services.shared import audit

# The audit writer (plans/rbac-redesign.md §3.8): diff keeps the changed fields only, in a
# JSON-ready form, and record adds the event to the caller's session without committing.


def test_diff_keeps_only_the_changed_fields():
    assert audit.diff({"a": 1, "b": "x"}, {"a": 2, "b": "x"}) == {"a": {"before": 1, "after": 2}}


def test_diff_of_a_creation_and_a_deletion():
    assert audit.diff({}, {"a": 1}) == {"a": {"before": None, "after": 1}}
    assert audit.diff({"a": 1}, {}) == {"a": {"before": 1, "after": None}}


def test_diff_values_are_json_ready():
    some_id = uuid.uuid4()
    when = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    changes = audit.diff({}, {"id": some_id, "role": CompanyRole.owner, "price": Decimal("12.50"), "at": when})
    assert changes == {
        "id": {"before": None, "after": str(some_id)},
        "role": {"before": None, "after": "owner"},
        "price": {"before": None, "after": 12.5},
        "at": {"before": None, "after": when.isoformat()},
    }


def test_an_enum_and_its_value_are_no_change():
    assert audit.diff({"role": CompanyRole.owner}, {"role": "owner"}) == {}


def test_record_adds_to_the_session_and_never_commits():
    db, actor, target, company = MagicMock(), MagicMock(), uuid.uuid4(), uuid.uuid4()
    event = audit.record(db, actor, AuditAction.member_removed, AuditTarget.user, target, company_id=company,
                         changes={"is_active": {"before": True, "after": False}})

    db.add.assert_called_once_with(event)
    db.commit.assert_not_called()
    db.flush.assert_not_called()
    assert isinstance(event, AuditEvent)
    assert (event.actor_id, event.action, event.target_type, event.target_id, event.company_id) == (
        actor.id, "member.removed", "user", target, company)


def test_record_by_the_system_with_no_changes():
    event = audit.record(MagicMock(), None, AuditAction.lottery_drawn, AuditTarget.concert, uuid.uuid4(),
                         company_id=None, changes={})
    assert (event.actor_id, event.company_id, event.changes) == (None, None, None)

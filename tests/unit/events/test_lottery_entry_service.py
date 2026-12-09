import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock

import pytest

from app.db.models.shared import DomainEvent
from app.exception.common import BadRequestError, ForbiddenError, NotFoundError

# ───────────────────────────────────────────────────────────────
# Id sentinels — plain MagicMock-based unit tests (no real DB), so any
# distinct UUIDs work: DEFAULT_ID stands in for "the id under test",
# OTHER_ID for "a second, different row", MISSING_ID for "doesn't exist".
# ───────────────────────────────────────────────────────────────

DEFAULT_ID = uuid.uuid4()
OTHER_ID = uuid.uuid4()
MISSING_ID = uuid.uuid4()

# ───────────────────────────────────────────────────────────────
# Helpers
# ───────────────────────────────────────────────────────────────


def business_adds(db):
    """db.add calls other than analytics outbox events (counted separately, in the outbox tests)."""
    return [c for c in db.add.call_args_list if not isinstance(c.args[0], DomainEvent)]


def make_mock_fan(id=DEFAULT_ID):
    fan = MagicMock()
    fan.id = id
    fan.role = "fan"
    fan.company_role = "editor" if fan.role == "manager" else None  # set with company_id
    fan.company_id = None
    return fan

def make_mock_manager(company_id=DEFAULT_ID):
    manager = MagicMock()
    manager.role = "manager"
    manager.company_role = "editor" if manager.role == "manager" else None  # set with company_id
    manager.company_id = company_id
    return manager

def make_mock_admin():
    admin = MagicMock()
    admin.role = "admin"
    admin.company_role = "editor" if admin.role == "manager" else None  # set with company_id
    admin.company_id = None
    return admin

def make_mock_concert(id=DEFAULT_ID, company_id=DEFAULT_ID):
    concert = MagicMock()
    concert.id = id
    concert.company_id = company_id
    return concert

def make_mock_ticket_type(id=DEFAULT_ID, concert_id=DEFAULT_ID):
    tt = MagicMock()
    tt.id = id
    tt.concert_id = concert_id
    return tt

def make_mock_campaign(id=DEFAULT_ID, ticket_type_id=DEFAULT_ID, max_entries_per_user=1, status="open",
                       entry_start_at=None, entry_end_at=None):
    # Defaults to an open campaign whose entry window contains "now".
    now = datetime.now(timezone.utc)
    campaign = MagicMock()
    campaign.id = id
    campaign.ticket_type_id = ticket_type_id
    campaign.max_entries_per_user = max_entries_per_user
    campaign.status = status
    campaign.entry_start_at = entry_start_at or now - timedelta(days=1)
    campaign.entry_end_at = entry_end_at or now + timedelta(days=1)
    return campaign

def model_get_side_effect(mapping: dict):
    def _side_effect(model, ident=None, **kwargs):
        return mapping.get(model)
    return _side_effect

# ───────────────────────────────────────────────────────────────
# apply_to_lottery
# ───────────────────────────────────────────────────────────────

class TestApplyToLottery:

    def test_non_fan_role_forbidden(self):
        from app.schema.events import LotteryEntryApply
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        data = LotteryEntryApply(campaign_id=DEFAULT_ID)

        with pytest.raises(ForbiddenError):
            LotteryEntryService.apply_to_lottery(db, data, make_mock_manager())

    def test_campaign_not_found(self):
        from app.db.models.events import LotteryCampaign
        from app.schema.events import LotteryEntryApply
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({LotteryCampaign: None})
        data = LotteryEntryApply(campaign_id=MISSING_ID)

        with pytest.raises(NotFoundError):
            LotteryEntryService.apply_to_lottery(db, data, make_mock_fan())

    def test_already_holds_a_live_ticket_rejected(self):
        from app.db.models.events import LotteryCampaign, TicketType
        from app.schema.events import LotteryEntryApply
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({
            LotteryCampaign: make_mock_campaign(),
            TicketType: make_mock_ticket_type(),
        })
        # existing_ticket lookup: db.query(Ticket).join(...).filter(...).first()
        db.query().join().filter().first.return_value = MagicMock()
        data = LotteryEntryApply(campaign_id=DEFAULT_ID)

        with pytest.raises(BadRequestError):
            LotteryEntryService.apply_to_lottery(db, data, make_mock_fan())

    def test_no_preference_ranked_rejected(self):
        from app.db.models.events import LotteryCampaign, LotteryPreference, TicketType
        from app.schema.events import LotteryEntryApply
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({
            LotteryCampaign: make_mock_campaign(),
            TicketType: make_mock_ticket_type(),
        })

        def query_side_effect(model, *cols):
            q = MagicMock()
            if model.__name__ == "Ticket":
                q.join.return_value.filter.return_value.first.return_value = None
            elif model is LotteryPreference:
                q.filter.return_value.first.return_value = None
            return q

        db.query.side_effect = query_side_effect
        data = LotteryEntryApply(campaign_id=DEFAULT_ID)

        with pytest.raises(BadRequestError):
            LotteryEntryService.apply_to_lottery(db, data, make_mock_fan())

    def test_entry_cap_reached_rejected(self):
        from app.db.models.events import LotteryCampaign, LotteryEntry, LotteryPreference, TicketType
        from app.schema.events import LotteryEntryApply
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({
            LotteryCampaign: make_mock_campaign(max_entries_per_user=1),
            TicketType: make_mock_ticket_type(),
        })

        def query_side_effect(model, *cols):
            q = MagicMock()
            if model.__name__ == "Ticket":
                q.join.return_value.filter.return_value.first.return_value = None
            elif model is LotteryPreference:
                q.filter.return_value.first.return_value = MagicMock()  # has ranked this tier
            elif model is LotteryEntry:
                q.filter.return_value.count.return_value = 1  # already used their one entry
            return q

        db.query.side_effect = query_side_effect
        data = LotteryEntryApply(campaign_id=DEFAULT_ID)

        with pytest.raises(BadRequestError):
            LotteryEntryService.apply_to_lottery(db, data, make_mock_fan())

    def test_success(self):
        from app.db.models.events import LotteryCampaign, LotteryEntry, LotteryPreference, TicketType
        from app.schema.events import LotteryEntryApply
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({
            LotteryCampaign: make_mock_campaign(max_entries_per_user=2),
            TicketType: make_mock_ticket_type(),
        })

        def query_side_effect(model, *cols):
            q = MagicMock()
            if model.__name__ == "Ticket":
                q.join.return_value.filter.return_value.first.return_value = None
            elif model is LotteryPreference:
                q.filter.return_value.first.return_value = MagicMock()
            elif model is LotteryEntry:
                q.filter.return_value.count.return_value = 0
            return q

        db.query.side_effect = query_side_effect
        data = LotteryEntryApply(campaign_id=DEFAULT_ID)

        result = LotteryEntryService.apply_to_lottery(db, data, make_mock_fan())

        # Two adds: the entry itself, plus the lottery_registered notification
        # _stage_entry now creates in the same transaction.
        assert len(business_adds(db)) == 2
        db.commit.assert_called_once()
        assert result is not None

# ───────────────────────────────────────────────────────────────
# apply_to_lotteries (batch) — the rules themselves are apply_to_lottery's,
# exercised above via the shared _stage_entry; what's specific here is the
# transaction boundary: every tier staged first, one commit for all of them,
# and nothing committed at all when any single tier is rejected.
# ───────────────────────────────────────────────────────────────

class TestApplyToLotteriesBatch:

    def _db_allowing(self, max_entries_per_user=2):
        from app.db.models.events import LotteryCampaign, LotteryEntry, LotteryPreference, TicketType

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({
            LotteryCampaign: make_mock_campaign(max_entries_per_user=max_entries_per_user),
            TicketType: make_mock_ticket_type(),
        })

        def query_side_effect(model, *cols):
            q = MagicMock()
            if model.__name__ == "Ticket":
                q.join.return_value.filter.return_value.first.return_value = None
            elif model is LotteryPreference:
                q.filter.return_value.first.return_value = MagicMock()
            elif model is LotteryEntry:
                q.filter.return_value.count.return_value = 0
            return q

        db.query.side_effect = query_side_effect
        return db

    def test_manager_forbidden(self):
        from app.schema.events import LotteryEntryApplyBatch
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        data = LotteryEntryApplyBatch(campaign_ids=[DEFAULT_ID])

        with pytest.raises(ForbiddenError):
            LotteryEntryService.apply_to_lotteries(db, data, make_mock_manager())
        db.commit.assert_not_called()

    def test_stages_every_tier_then_commits_once(self):
        from app.schema.events import LotteryEntryApplyBatch
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = self._db_allowing()
        data = LotteryEntryApplyBatch(campaign_ids=[DEFAULT_ID, OTHER_ID, MISSING_ID])

        result = LotteryEntryService.apply_to_lotteries(db, data, make_mock_fan())

        assert len(result) == 3
        # 2 adds per tier: the entry itself, plus its lottery_registered
        # notification (_stage_entry creates both in the same transaction).
        assert len(business_adds(db)) == 6
        # One commit for the whole submission, not one per tier — that's what
        # makes it all-or-nothing, and what keeps it to a single rate-limit slot.
        db.commit.assert_called_once()
        assert db.flush.call_count == 3

    def test_one_bad_tier_commits_nothing(self):
        from app.db.models.events import LotteryCampaign, LotteryEntry, LotteryPreference, TicketType
        from app.schema.events import LotteryEntryApplyBatch
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({
            LotteryCampaign: make_mock_campaign(max_entries_per_user=2),
            TicketType: make_mock_ticket_type(),
        })

        # Second tier has no ranked preference — the require_preference rule
        # rejects it after the first tier has already been staged.
        preference_lookups = [MagicMock(), None]

        def query_side_effect(model, *cols):
            q = MagicMock()
            if model.__name__ == "Ticket":
                q.join.return_value.filter.return_value.first.return_value = None
            elif model is LotteryPreference:
                q.filter.return_value.first.side_effect = lambda: preference_lookups.pop(0)
            elif model is LotteryEntry:
                q.filter.return_value.count.return_value = 0
            return q

        db.query.side_effect = query_side_effect
        data = LotteryEntryApplyBatch(campaign_ids=[DEFAULT_ID, OTHER_ID])

        with pytest.raises(BadRequestError):
            LotteryEntryService.apply_to_lotteries(db, data, make_mock_fan())

        # The first tier was staged, but never committed — get_db's close()
        # discards the transaction, so the fan ends up with no entries at all
        # rather than the partial state a per-tier client loop would leave.
        # 2 adds: the first tier's entry plus its notification; the second
        # tier fails its preference check before ever reaching db.add.
        assert len(business_adds(db)) == 2
        db.commit.assert_not_called()

    def test_rejects_duplicate_campaign_ids(self):
        import pydantic

        from app.schema.events import LotteryEntryApplyBatch

        with pytest.raises(pydantic.ValidationError):
            LotteryEntryApplyBatch(campaign_ids=[DEFAULT_ID, DEFAULT_ID])

    def test_rejects_empty_list(self):
        import pydantic

        from app.schema.events import LotteryEntryApplyBatch

        with pytest.raises(pydantic.ValidationError):
            LotteryEntryApplyBatch(campaign_ids=[])

# ───────────────────────────────────────────────────────────────
# get_my_entries / get_entries_for_campaign
# ───────────────────────────────────────────────────────────────

class TestGetEntries:

    def test_get_my_entries_found(self):
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.query().options().filter().all.return_value = [MagicMock()]

        result = LotteryEntryService.get_my_entries(db, make_mock_fan())
        assert result is not None

    def test_get_my_entries_empty(self):
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.query().options().filter().all.return_value = []

        result = LotteryEntryService.get_my_entries(db, make_mock_fan())
        assert result == []

    def test_get_entries_for_campaign_not_found(self):
        from app.db.models.events import LotteryCampaign
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({LotteryCampaign: None})

        with pytest.raises(NotFoundError):
            LotteryEntryService.get_entries_for_campaign(db, MISSING_ID, make_mock_admin())

    def test_get_entries_for_campaign_manager_wrong_company_forbidden(self):
        from app.db.models.events import Concert, LotteryCampaign, TicketType
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({
            LotteryCampaign: make_mock_campaign(),
            TicketType: make_mock_ticket_type(),
            Concert: make_mock_concert(company_id=OTHER_ID),
        })
        manager = make_mock_manager(company_id=DEFAULT_ID)

        with pytest.raises(ForbiddenError):
            LotteryEntryService.get_entries_for_campaign(db, DEFAULT_ID, manager)

    def test_get_entries_for_campaign_success(self):
        from app.db.models.events import Concert, LotteryCampaign, TicketType
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({
            LotteryCampaign: make_mock_campaign(),
            TicketType: make_mock_ticket_type(),
            Concert: make_mock_concert(),
        })
        db.query().filter().all.return_value = [MagicMock()]

        result = LotteryEntryService.get_entries_for_campaign(db, DEFAULT_ID, make_mock_admin())
        assert result is not None

    def test_get_entries_for_campaign_empty(self):
        from app.db.models.events import Concert, LotteryCampaign, TicketType
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({
            LotteryCampaign: make_mock_campaign(),
            TicketType: make_mock_ticket_type(),
            Concert: make_mock_concert(),
        })
        db.query().filter().all.return_value = []

        result = LotteryEntryService.get_entries_for_campaign(db, DEFAULT_ID, make_mock_admin())
        assert result == []


# ───────────────────────────────────────────────────────────────
# Campaign status / entry window (_stage_entry)
# ───────────────────────────────────────────────────────────────

class TestApplyCampaignWindow:

    def _apply(self, campaign):
        from app.db.models.events import LotteryCampaign, TicketType
        from app.schema.events import LotteryEntryApply
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({LotteryCampaign: campaign, TicketType: make_mock_ticket_type()})
        LotteryEntryService.apply_to_lottery(db, LotteryEntryApply(campaign_id=DEFAULT_ID), make_mock_fan())
        return db

    @pytest.mark.parametrize("status", ["drawn", "completed"])
    def test_rejects_campaign_that_is_not_open(self, status):
        with pytest.raises(BadRequestError, match="no longer accepting"):
            self._apply(make_mock_campaign(status=status))

    def test_rejects_cancelled_campaign(self):
        with pytest.raises(BadRequestError, match="cancelled"):
            self._apply(make_mock_campaign(status="cancelled"))

    def test_rejects_before_entry_window(self):
        now = datetime.now(timezone.utc)
        campaign = make_mock_campaign(entry_start_at=now + timedelta(hours=1), entry_end_at=now + timedelta(days=1))
        with pytest.raises(BadRequestError, match="haven't opened"):
            self._apply(campaign)

    def test_rejects_after_entry_window(self):
        now = datetime.now(timezone.utc)
        campaign = make_mock_campaign(entry_start_at=now - timedelta(days=2), entry_end_at=now - timedelta(hours=1))
        with pytest.raises(BadRequestError, match="have closed"):
            self._apply(campaign)

    def test_loads_campaign_with_share_lock(self):
        from app.db.models.events import LotteryCampaign, TicketType
        from app.schema.events import LotteryEntryApply
        from app.services.events.lottery_entry_service import LotteryEntryService

        db = MagicMock()
        db.get.side_effect = model_get_side_effect({LotteryCampaign: make_mock_campaign(status="drawn"), TicketType: make_mock_ticket_type()})
        with pytest.raises(BadRequestError):
            LotteryEntryService.apply_to_lottery(db, LotteryEntryApply(campaign_id=DEFAULT_ID), make_mock_fan())

        campaign_call = next(c for c in db.get.call_args_list if c.args[0] is LotteryCampaign)
        assert campaign_call.kwargs["with_for_update"] == {"read": True}
        assert campaign_call.kwargs["populate_existing"] is True

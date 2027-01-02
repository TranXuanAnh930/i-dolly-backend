import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

import pytest

from app.db.models.events import Concert, LotteryCampaign, LotteryEntry, LotteryPreference, TicketType
from app.db.models.shared import AuditEvent, DomainEvent
from app.exception.common import BadRequestError, ForbiddenError, NotFoundError

# ─────────────────────────────────────────────────────────────
# Id sentinels — see test_services.py's own note: plain MagicMock-based
# unit tests (no real DB), any distinct UUIDs work.
# ─────────────────────────────────────────────────────────────

CONCERT_ID = uuid.uuid4()
COMPANY_ID = uuid.uuid4()
OTHER_COMPANY_ID = uuid.uuid4()
VIP_TT_ID = uuid.uuid4()
PREMIUM_TT_ID = uuid.uuid4()
VIP_CAMPAIGN_ID = uuid.uuid4()
PREMIUM_CAMPAIGN_ID = uuid.uuid4()

PAST = datetime.now(timezone.utc) - timedelta(hours=1)
FUTURE = datetime.now(timezone.utc) + timedelta(hours=1)

# ─────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────

def make_mock_user(role="fan", company_id=None, id=None):
    user = MagicMock()
    user.id = id or uuid.uuid4()
    user.role = role
    user.company_role = "editor" if user.role == "manager" else None  # set with company_id
    user.company_id = company_id
    return user

def business_adds(db):
    """db.add calls other than analytics outbox and audit events (counted separately)."""
    return [c for c in db.add.call_args_list if not isinstance(c.args[0], (DomainEvent, AuditEvent))]



def make_mock_concert(id=CONCERT_ID, company_id=COMPANY_ID):
    concert = MagicMock()
    concert.id = id
    concert.company_id = company_id
    return concert


def make_mock_ticket_type(id, concert_id=CONCERT_ID, total_quantity=10, sold_quantity=0):
    tt = MagicMock()
    tt.id = id
    tt.concert_id = concert_id
    tt.total_quantity = total_quantity
    tt.sold_quantity = sold_quantity
    return tt


def make_mock_campaign(id, ticket_type_id, status="open", entry_end_at=PAST, payment_deadline_hours=48):
    campaign = MagicMock()
    campaign.id = id
    campaign.ticket_type_id = ticket_type_id
    campaign.status = status
    campaign.entry_end_at = entry_end_at
    campaign.payment_deadline_hours = payment_deadline_hours
    return campaign


def make_mock_preference(user_id, ticket_type_id, rank):
    pref = MagicMock()
    pref.user_id = user_id
    pref.ticket_type_id = ticket_type_id
    pref.rank = rank
    return pref


def make_mock_entry(id, campaign, user_id, status="pending"):
    entry = MagicMock()
    entry.id = id
    entry.campaign_id = campaign.id
    entry.campaign = campaign  # accessed directly, mirrors the real
    # selectinload(LotteryEntry.campaign) eager-load in the service
    entry.user_id = user_id
    entry.status = status
    return entry


def make_mock_db(concert=None, ticket_types=None, campaigns=None, preferences=None, entries=None):
    """Dispatches db.query(Model) on the model class — a plain
    MagicMock().query ignores call args and can't tell db.query(Concert)
    apart from db.query(TicketType) on its own, same idea as
    test_services.py's model_get_side_effect, adapted for the
    filter()/with_for_update()/options()/all() chains draw_lottery uses."""
    db = MagicMock()

    def query_side_effect(model):
        q = MagicMock()
        if model is Concert:
            q.filter.return_value.first.return_value = concert
        elif model is TicketType:
            q.filter.return_value.with_for_update.return_value.all.return_value = ticket_types or []
        elif model is LotteryCampaign:
            q.filter.return_value.with_for_update.return_value.all.return_value = campaigns or []
        elif model is LotteryPreference:
            q.filter.return_value.all.return_value = preferences or []
        elif model is LotteryEntry:
            q.filter.return_value.options.return_value.with_for_update.return_value.all.return_value = entries or []
        return q

    db.query.side_effect = query_side_effect
    return db


class _DeterministicRandom:
    """Stand-in for secrets.SystemRandom() that picks the first k
    candidates (in list order) instead of a random subset, so tests can
    assert exact winners/losers instead of just counts. Like the real one, it
    refuses to pick more than there are."""
    def sample(self, population, k):
        if k > len(population):
            raise ValueError("Sample larger than population or is negative")
        return list(population)[:k]


def _patched_random():
    return patch("app.services.events.lottery_draw_service.secrets.SystemRandom", return_value=_DeterministicRandom())


# ─────────────────────────────────────────────────────────────
# draw_lottery
# ─────────────────────────────────────────────────────────────

class TestDrawLottery:

    def test_draw_commits_and_leaves_post_commit_steps_to_the_task(self):
        """bugs.md #25: the draw ends at its commit. Clearing the cache and notifying managers of
        completion now run in draw_lottery_task, outside the draw's failure path, so a failure in
        either can never report a committed draw as failed."""
        from app.services.events.lottery_draw_service import LotteryDrawService

        concert = make_mock_concert()
        vip_tt = make_mock_ticket_type(VIP_TT_ID, total_quantity=5, sold_quantity=0)
        campaign = make_mock_campaign(VIP_CAMPAIGN_ID, VIP_TT_ID)
        db = make_mock_db(concert=concert, ticket_types=[vip_tt], campaigns=[campaign], preferences=[], entries=[])
        manager = make_mock_user(role="manager", company_id=COMPANY_ID)

        with _patched_random(), \
             patch("app.services.events.concert_service.ConcertService.notify_managers_of_draw_completion") as notify, \
             patch("app.cache.invalidation.CacheInvalidation.delete_cached_concert_detail") as invalidate:
            LotteryDrawService.draw_lottery(db, manager, CONCERT_ID)

        db.commit.assert_called_once()
        notify.assert_not_called()
        invalidate.assert_not_called()

    def test_single_preference_entries_under_capacity_all_win(self):
        from app.services.events.lottery_draw_service import LotteryDrawService

        vip_tt = make_mock_ticket_type(VIP_TT_ID, total_quantity=5, sold_quantity=0)
        campaign = make_mock_campaign(VIP_CAMPAIGN_ID, VIP_TT_ID)
        fan_ids = [uuid.uuid4() for _ in range(3)]
        prefs = [make_mock_preference(fid, VIP_TT_ID, rank=1) for fid in fan_ids]
        entries = [make_mock_entry(uuid.uuid4(), campaign, fid) for fid in fan_ids]

        db = make_mock_db(
            concert=make_mock_concert(),
            ticket_types=[vip_tt],
            campaigns=[campaign],
            preferences=prefs,
            entries=entries,
        )
        manager = make_mock_user(role="manager", company_id=COMPANY_ID)

        with _patched_random():
            LotteryDrawService.draw_lottery(db, manager, CONCERT_ID)

        assert all(e.status == "won" for e in entries)
        assert vip_tt.sold_quantity == 3
        assert campaign.status == "drawn"
        # Per winner: 1 Ticket + 1 lottery_result Notification + 1
        # lottery_payment_reminder Notification (fired once, at draw time —
        # see draw_lottery's own comment). No losers here, so nothing extra
        # from that branch.
        assert len(business_adds(db)) == 9

    def test_payment_reminder_notification_carries_the_new_ticket_id(self):
        """Regression test: new_ticket.id used to be read before the session
        ever flushed, so the Ticket column's default=uuid.uuid4 hadn't run
        yet and every lottery_payment_reminder notification was created with
        ticket_id=NULL — the frontend's "complete your payment" notification
        then linked to a dead /history/tickets/null. draw_lottery now assigns
        the id explicitly so it's available immediately."""
        from app.db.models.events import Ticket
        from app.db.models.shared import Notification
        from app.schema.shared import NotificationType
        from app.services.events.lottery_draw_service import LotteryDrawService

        vip_tt = make_mock_ticket_type(VIP_TT_ID, total_quantity=5, sold_quantity=0)
        campaign = make_mock_campaign(VIP_CAMPAIGN_ID, VIP_TT_ID)
        fan_id = uuid.uuid4()
        prefs = [make_mock_preference(fan_id, VIP_TT_ID, rank=1)]
        entries = [make_mock_entry(uuid.uuid4(), campaign, fan_id)]

        db = make_mock_db(
            concert=make_mock_concert(),
            ticket_types=[vip_tt],
            campaigns=[campaign],
            preferences=prefs,
            entries=entries,
        )
        manager = make_mock_user(role="manager", company_id=COMPANY_ID)

        with _patched_random():
            LotteryDrawService.draw_lottery(db, manager, CONCERT_ID)

        added = [call.args[0] for call in db.add.call_args_list]
        ticket = next(obj for obj in added if isinstance(obj, Ticket))
        reminder = next(obj for obj in added if isinstance(obj, Notification) and obj.type == NotificationType.lottery_payment_reminder)

        assert ticket.id is not None
        assert reminder.ticket_id == ticket.id

    def test_single_preference_entries_over_capacity_some_lose(self):
        from app.services.events.lottery_draw_service import LotteryDrawService

        vip_tt = make_mock_ticket_type(VIP_TT_ID, total_quantity=2, sold_quantity=0)
        campaign = make_mock_campaign(VIP_CAMPAIGN_ID, VIP_TT_ID)
        fan_ids = [uuid.uuid4() for _ in range(5)]
        prefs = [make_mock_preference(fid, VIP_TT_ID, rank=1) for fid in fan_ids]
        entries = [make_mock_entry(uuid.uuid4(), campaign, fid) for fid in fan_ids]

        db = make_mock_db(
            concert=make_mock_concert(),
            ticket_types=[vip_tt],
            campaigns=[campaign],
            preferences=prefs,
            entries=entries,
        )
        manager = make_mock_user(role="manager", company_id=COMPANY_ID)

        with _patched_random():
            LotteryDrawService.draw_lottery(db, manager, CONCERT_ID)

        won = [e for e in entries if e.status == "won"]
        lost = [e for e in entries if e.status == "lost"]
        assert len(won) == 2
        assert len(lost) == 3
        assert vip_tt.sold_quantity == 2
        assert won == entries[:2]  # deterministic sampling picks the first k in list order

    def test_two_preferences_rank_cascade(self):
        """Fan Y wins their rank-1 tier (VIP); Fan X loses VIP at rank 1
        but rolls into their rank-2 tier (Premium) since they aren't in
        the won set yet — the exact scenario the rank-outer/tier-inner
        loop order exists to handle correctly."""
        from app.services.events.lottery_draw_service import LotteryDrawService

        vip_tt = make_mock_ticket_type(VIP_TT_ID, total_quantity=1, sold_quantity=0)
        premium_tt = make_mock_ticket_type(PREMIUM_TT_ID, total_quantity=1, sold_quantity=0)
        vip_campaign = make_mock_campaign(VIP_CAMPAIGN_ID, VIP_TT_ID)
        premium_campaign = make_mock_campaign(PREMIUM_CAMPAIGN_ID, PREMIUM_TT_ID)

        fan_x = uuid.uuid4()
        fan_y = uuid.uuid4()

        prefs = [
            make_mock_preference(fan_y, VIP_TT_ID, rank=1),
            make_mock_preference(fan_x, VIP_TT_ID, rank=1),
            make_mock_preference(fan_x, PREMIUM_TT_ID, rank=2),
        ]
        # Order matters — _DeterministicRandom picks the first k, so
        # listing fan_y's entry first means fan_y wins the VIP rank-1 draw.
        entry_y_vip = make_mock_entry(uuid.uuid4(), vip_campaign, fan_y)
        entry_x_vip = make_mock_entry(uuid.uuid4(), vip_campaign, fan_x)
        entry_x_premium = make_mock_entry(uuid.uuid4(), premium_campaign, fan_x)
        entries = [entry_y_vip, entry_x_vip, entry_x_premium]

        db = make_mock_db(
            concert=make_mock_concert(),
            ticket_types=[vip_tt, premium_tt],
            campaigns=[vip_campaign, premium_campaign],
            preferences=prefs,
            entries=entries,
        )
        manager = make_mock_user(role="manager", company_id=COMPANY_ID)

        with _patched_random():
            LotteryDrawService.draw_lottery(db, manager, CONCERT_ID)

        assert entry_y_vip.status == "won"
        assert entry_x_vip.status == "lost"
        assert entry_x_premium.status == "won"
        assert vip_tt.sold_quantity == 1
        assert premium_tt.sold_quantity == 1

    def test_campaign_already_closed_is_a_no_op(self):
        from app.services.events.lottery_draw_service import LotteryDrawService

        db = make_mock_db(
            concert=make_mock_concert(),
            ticket_types=[make_mock_ticket_type(VIP_TT_ID)],
            campaigns=[],  # nothing with status == "open" left to draw
            preferences=[],
            entries=[],
        )
        manager = make_mock_user(role="manager", company_id=COMPANY_ID)

        with pytest.raises(BadRequestError):
            LotteryDrawService.draw_lottery(db, manager, CONCERT_ID)

        db.commit.assert_not_called()

    def test_entries_still_open_rejects_whole_draw(self):
        from app.services.events.lottery_draw_service import LotteryDrawService

        campaign = make_mock_campaign(VIP_CAMPAIGN_ID, VIP_TT_ID, entry_end_at=FUTURE)
        db = make_mock_db(
            concert=make_mock_concert(),
            ticket_types=[make_mock_ticket_type(VIP_TT_ID)],
            campaigns=[campaign],
            preferences=[],
            entries=[],
        )
        manager = make_mock_user(role="manager", company_id=COMPANY_ID)

        with pytest.raises(BadRequestError):
            LotteryDrawService.draw_lottery(db, manager, CONCERT_ID)

        assert campaign.status == "open"  # untouched
        db.commit.assert_not_called()

    def test_manager_from_other_company_is_forbidden(self):
        from app.services.events.lottery_draw_service import LotteryDrawService

        db = make_mock_db(
            concert=make_mock_concert(company_id=COMPANY_ID),
            ticket_types=[make_mock_ticket_type(VIP_TT_ID)],
            campaigns=[make_mock_campaign(VIP_CAMPAIGN_ID, VIP_TT_ID)],
            preferences=[],
            entries=[],
        )
        other_manager = make_mock_user(role="manager", company_id=OTHER_COMPANY_ID)

        with pytest.raises(ForbiddenError):
            LotteryDrawService.draw_lottery(db, other_manager, CONCERT_ID)

    def test_fan_role_is_forbidden(self):
        """_user_scope_violation used to check `role == "user"` — a typo,
        since this project's roles are admin/manager/fan, so a fan was
        never actually rejected by this check. Now fixed to `role == "fan"`;
        this asserts the corrected behavior."""
        from app.services.events.lottery_draw_service import LotteryDrawService

        vip_tt = make_mock_ticket_type(VIP_TT_ID, total_quantity=1, sold_quantity=0)
        campaign = make_mock_campaign(VIP_CAMPAIGN_ID, VIP_TT_ID)
        db = make_mock_db(
            concert=make_mock_concert(),
            ticket_types=[vip_tt],
            campaigns=[campaign],
            preferences=[],
            entries=[],
        )
        fan = make_mock_user(role="fan", company_id=None)

        with pytest.raises(ForbiddenError):
            LotteryDrawService.draw_lottery(db, fan, CONCERT_ID)

    def test_no_ticket_types_for_concert(self):
        from app.services.events.lottery_draw_service import LotteryDrawService

        db = make_mock_db(concert=make_mock_concert(), ticket_types=[], campaigns=[], preferences=[], entries=[])
        manager = make_mock_user(role="manager", company_id=COMPANY_ID)

        with pytest.raises(NotFoundError):
            LotteryDrawService.draw_lottery(db, manager, CONCERT_ID)

    def test_concert_not_found(self):
        from app.services.events.lottery_draw_service import LotteryDrawService

        db = make_mock_db(concert=None)
        manager = make_mock_user(role="manager", company_id=COMPANY_ID)

        with pytest.raises(NotFoundError):
            LotteryDrawService.draw_lottery(db, manager, CONCERT_ID)


# ─────────────────────────────────────────────────────────────
# How much work a big draw takes (bugs.md #24)
# ─────────────────────────────────────────────────────────────

class CountingList(list):
    """A list that counts how many items are read from it by looping over it."""
    def __init__(self, items):
        super().__init__(items)
        self.read = 0

    def __iter__(self):
        for item in super().__iter__():
            self.read += 1
            yield item


class BigDraw:
    """`fans` fans who each ranked and applied to every one of `tiers` tiers, in a different order:
    fan 0 ranks tier 0 first, fan 1 ranks tier 1 first, and so on."""

    def __init__(self, fans=30, tiers=4, seats=3):
        self.ticket_types = [make_mock_ticket_type(uuid.uuid4(), total_quantity=seats) for _ in range(tiers)]
        self.campaigns = [make_mock_campaign(uuid.uuid4(), tt.id) for tt in self.ticket_types]
        self.fans = [uuid.uuid4() for _ in range(fans)]
        self.rank = {
            (fan, self.ticket_types[tier].id): (tier - number) % tiers + 1
            for number, fan in enumerate(self.fans) for tier in range(tiers)
        }
        self.preferences = CountingList(make_mock_preference(fan, tt_id, rank) for (fan, tt_id), rank in self.rank.items())
        self.entries = CountingList(make_mock_entry(uuid.uuid4(), campaign, fan) for fan in self.fans for campaign in self.campaigns)

    def draw(self):
        from app.services.events.lottery_draw_service import LotteryDrawService
        db = make_mock_db(concert=make_mock_concert(), ticket_types=self.ticket_types, campaigns=self.campaigns,
                          preferences=self.preferences, entries=self.entries)
        with _patched_random():
            result = LotteryDrawService.draw_lottery(db, make_mock_user(role="manager", company_id=COMPANY_ID), CONCERT_ID)
        self.reads = (self.preferences.read, self.entries.read)
        return result

    def rank_of(self, entry):
        return self.rank[entry.user_id, entry.campaign.ticket_type_id]


class TestDrawCost:

    def test_the_preferences_are_read_once_not_once_per_entry(self):
        big = BigDraw()
        big.draw()
        preferences_read, _ = big.reads
        assert preferences_read <= len(big.preferences)

    def test_the_entries_are_not_read_again_for_every_rank_and_tier(self):
        big = BigDraw(tiers=4)  # 4 ranks x 4 tiers = 16 rounds
        big.draw()
        _, entries_read = big.reads
        assert entries_read <= 5 * len(big.entries)


class TestDrawOutcome:

    def test_everyone_gets_their_first_choice_when_there_is_room(self):
        big = BigDraw(fans=20, tiers=4, seats=5)
        big.draw()
        won = [e for e in big.entries if e.status == "won"]
        assert sorted(e.user_id for e in won) == sorted(big.fans)  # each fan won exactly once
        assert {big.rank_of(e) for e in won} == {1}

    def test_a_fan_who_won_takes_no_seat_in_a_later_round(self):
        """Tier 0 has room for everyone who wants it first. Those fans also applied to tier 1 as
        their 2nd to 4th choice, and must not take its seats."""
        big = BigDraw(fans=20, tiers=4, seats=0)
        big.ticket_types[0].total_quantity = 5
        big.ticket_types[1].total_quantity = 20
        big.draw()
        won = [e for e in big.entries if e.status == "won"]
        assert sorted(e.user_id for e in won) == sorted(big.fans)
        assert [tt.sold_quantity for tt in big.ticket_types] == [5, 15, 0, 0]

    def test_an_entry_without_a_ranking_stops_the_draw(self):
        """Skipping it would record the fan as lost without ever having been drawn."""
        from app.services.events.lottery_draw_service import LotteryDrawService
        tier = make_mock_ticket_type(VIP_TT_ID)
        campaign = make_mock_campaign(VIP_CAMPAIGN_ID, VIP_TT_ID)
        db = make_mock_db(concert=make_mock_concert(), ticket_types=[tier], campaigns=[campaign],
                          preferences=[], entries=[make_mock_entry(uuid.uuid4(), campaign, uuid.uuid4())])
        with pytest.raises(KeyError):
            LotteryDrawService.draw_lottery(db, make_mock_user(role="manager", company_id=COMPANY_ID), CONCERT_ID)
        db.commit.assert_not_called()

    def test_a_scarce_tier_goes_to_those_who_ranked_it_higher(self):
        big = BigDraw(fans=20, tiers=4, seats=0)
        big.ticket_types[2].total_quantity = 7  # 5 fans rank it first, 5 second
        result = big.draw()
        won = [e for e in big.entries if e.status == "won"]
        assert sorted(big.rank_of(e) for e in won) == [1] * 5 + [2] * 2
        assert all(e.status == "lost" for e in big.entries if e not in won)
        assert len(result.lost_user_ids) == 13

import importlib
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from app.celery_app import celery_app
from app.db.models.events import Concert, ConcertPerformer, DirectSaleCampaign, LotteryCampaign, TicketType
from app.db.models.talent import ManagementCompany
from app.db.session import engine
from app.services.events.concert_service import ConcertService
from app.services.events.demo_schedule_service import DEMO_COMPANY_EMAILS, DemoScheduleService
from app.tasks import maintenance
from tests.integration._concurrency import db_session, run_concurrently

# A demo concert that is over gets its next show; nothing else ever does.

NOW = datetime.now(timezone.utc)


@pytest.fixture
def demo(seed):
    """A demo company and a factory for its concerts: one direct-sale tier, one lottery tier."""
    company = seed.company()
    company.contact_email = DEMO_COMPANY_EMAILS[0]
    seed.db.commit()
    venue = seed.venue()

    def make(starts_in: timedelta, status: str = "completed", company_id=None, direct: bool = True, title=None) -> Concert:
        concert = seed.concert(company_id or company.id, venue.id)
        concert.status, concert.event_datetime = status, NOW + starts_in
        concert.doors_open_at = concert.event_datetime - timedelta(hours=1)
        concert.title = title or concert.title
        seed.db.commit()
        if direct:
            tier = seed.ticket_type(concert.id, sale_method="direct", price=6800)
            tier.sold_quantity = 7
        seed.ticket_type(concert.id, sale_method="lottery", price=5500)
        seed.save(ConcertPerformer(concert_id=concert.id, group_id=seed.group(company.id).id))
        seed.db.commit()
        return concert

    make.company = company
    yield make
    with db_session() as db:
        db.query(Concert).filter(Concert.company_id == company.id).delete(synchronize_session=False)
        db.commit()


def schedule() -> list[uuid.UUID]:
    with db_session() as db:
        return DemoScheduleService.schedule_next_shows(db)


def shows(concert: Concert) -> int:
    with db_session() as db:
        return db.query(Concert).filter(Concert.title == concert.title).count()


def test_a_finished_concert_gets_a_new_show_that_is_on_sale(demo):
    old = demo(timedelta(days=-1))

    [new_id] = schedule()

    with db_session() as db:
        new, before = db.get(Concert, new_id), db.get(Concert, old.id)
        assert (new.title, new.venue_id, new.capacity, new.status.value) == (old.title, old.venue_id, old.capacity, "on_sale")
        assert timedelta(weeks=5) - timedelta(days=1) < new.event_datetime - NOW < timedelta(weeks=10)
        assert new.event_datetime.timetz() == before.event_datetime.timetz()
        assert new.event_datetime - new.doors_open_at == timedelta(hours=1)
        assert [p.group_id for p in new.performers] == [p.group_id for p in before.performers]
        # The finished show is left as it was.
        assert (before.event_datetime, before.status.value) == (old.event_datetime, "completed")
        assert sorted(t.sold_quantity for t in before.ticket_types) == [0, 7]

        tiers = {t.sale_method.value: t for t in new.ticket_types}
        assert {k: (t.price, t.total_quantity, t.sold_quantity) for k, t in tiers.items()} == {
            "direct": (6800, 100, 0), "lottery": (5500, 100, 0),
        }
        sale = db.query(DirectSaleCampaign).filter_by(ticket_type_id=tiers["direct"].id).one()
        lottery = db.query(LotteryCampaign).filter_by(ticket_type_id=tiers["lottery"].id).one()
        assert sale.sale_end_at == new.event_datetime
        assert lottery.entry_end_at == new.event_datetime - timedelta(days=10)
        assert max(sale.sale_start_at, lottery.entry_start_at) <= datetime.now(timezone.utc)


def test_only_the_latest_show_is_copied_and_only_once(demo):
    first = demo(timedelta(days=-60), title="Encore")
    demo(timedelta(days=-1), title="Encore")

    assert len(schedule()) == 1
    assert schedule() == []
    assert shows(first) == 3


@pytest.mark.parametrize("starts_in, status", [(timedelta(days=5), "on_sale"), (timedelta(days=5), "cancelled")])
def test_an_upcoming_show_is_not_replaced_even_if_cancelled(demo, starts_in, status):
    demo(starts_in, status)

    assert schedule() == []


def test_lottery_only_concerts_and_other_companies_are_left_alone(demo, seed):
    demo(timedelta(days=-1), direct=False)
    demo(timedelta(days=-1), company_id=seed.company().id)

    assert schedule() == []


def test_shows_that_ended_together_come_back_on_different_weeks(demo):
    for _ in range(4):
        demo(timedelta(days=-1))

    with db_session() as db:
        new_ids = DemoScheduleService.schedule_next_shows(db)
        dates = sorted(db.get(Concert, i).event_datetime for i in new_ids)
    assert len(dates) == 4
    assert all(b - a >= timedelta(days=3) for a, b in zip(dates, dates[1:], strict=False))


def test_two_runs_at_once_add_one_show(demo):
    concert = demo(timedelta(days=-1))

    outcomes = run_concurrently([schedule, schedule])

    assert sorted(len(o.result) for o in outcomes) == [0, 1]
    assert shows(concert) == 2


def test_it_is_off_unless_the_setting_is_on(demo, monkeypatch):
    concert = demo(timedelta(days=-1))

    assert maintenance.settings.DEMO_AUTO_SCHEDULE is False
    assert maintenance.schedule_demo_shows() == 0
    assert shows(concert) == 1

    monkeypatch.setattr(maintenance.settings, "DEMO_AUTO_SCHEDULE", True)
    assert maintenance.schedule_demo_shows() == 1
    assert "app.tasks.maintenance.schedule_demo_shows" in {e["task"] for e in celery_app.conf.beat_schedule.values()}


@pytest.mark.parametrize("script", ["seed", "seed_ja"])
def test_a_seeded_demo_stays_on_sale_for_a_year(monkeypatch, script):
    """Both jobs, once a day for a year after the seed script runs."""
    module = importlib.import_module(f"scripts.{script}")
    for target in {module, importlib.import_module("scripts.seed")}:
        monkeypatch.setattr(target, "upload_fixture", lambda filename, subfolder: f"/uploads/{subfolder}/{filename}")
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            module.seed(db)
            assert db.query(ManagementCompany).filter(ManagementCompany.contact_email.in_(DEMO_COMPANY_EMAILS)).count() == 3
            for day in range(1, 366):
                now = NOW + timedelta(days=day)
                ConcertService.complete_past_concerts(db, now)
                DemoScheduleService.schedule_next_shows(db, now)
                direct = (
                    db.query(Concert.id).join(TicketType, TicketType.concert_id == Concert.id)
                    .join(DirectSaleCampaign, DirectSaleCampaign.ticket_type_id == TicketType.id)
                    .filter(Concert.event_datetime > now, DirectSaleCampaign.sale_end_at > now).distinct().count()
                )
                lotteries = (
                    db.query(Concert.id).join(TicketType, TicketType.concert_id == Concert.id)
                    .join(LotteryCampaign, LotteryCampaign.ticket_type_id == TicketType.id)
                    .filter(LotteryCampaign.entry_end_at > now).distinct().count()
                )
                assert direct >= 4 and lotteries >= 1, f"day {day}: {direct} on sale, {lotteries} lotteries open"
            assert db.query(Concert).count() < 80
        transaction.rollback()

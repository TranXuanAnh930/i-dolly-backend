from datetime import datetime, timedelta, timezone

import pytest

from app.cache.invalidation import concert_detail_key, group_detail_key
from app.celery_app import celery_app
from app.db.models.events import Concert
from app.tasks.maintenance import complete_past_concerts
from tests.conftest import fake_redis
from tests.integration._concurrency import db_session

# bugs.md #47: a concert becomes `completed` by itself, a few hours after it starts.


@pytest.fixture
def concert_at(seed):
    company, venue = seed.company(), seed.venue()

    def make(started_ago: timedelta, status: str = "on_sale") -> Concert:
        concert = seed.concert(company.id, venue.id)
        concert.status = status
        concert.event_datetime = datetime.now(timezone.utc) - started_ago
        seed.db.commit()
        return concert
    return make


def status_of(concert: Concert) -> str:
    with db_session() as db:
        return db.get(Concert, concert.id).status.value


@pytest.mark.parametrize("before, after", [
    ("scheduled", "completed"), ("on_sale", "completed"), ("sold_out", "completed"),
    ("cancelled", "cancelled"),
])
def test_a_concert_that_is_over_is_completed_unless_it_was_cancelled(concert_at, before, after):
    concert = concert_at(timedelta(days=1), before)

    complete_past_concerts()

    assert status_of(concert) == after


@pytest.mark.parametrize("started_ago, expected", [
    (timedelta(hours=6, minutes=1), "completed"),
    (timedelta(hours=5, minutes=59), "on_sale"),  # may still be playing
    (timedelta(days=-1), "on_sale"),
])
def test_it_waits_until_the_show_has_had_time_to_finish(concert_at, started_ago, expected):
    concert = concert_at(started_ago)

    complete_past_concerts()

    assert status_of(concert) == expected


def test_a_second_run_finds_nothing(concert_at):
    concert_at(timedelta(days=1))

    assert complete_past_concerts() >= 1
    assert complete_past_concerts() == 0


def test_cached_pages_showing_the_concert_are_cleared(concert_at):
    concert = concert_at(timedelta(days=1))
    keys = ["concerts:events_page", "concerts:manager_events_page", concert_detail_key(concert.id), group_detail_key("any")]
    for key in keys:
        fake_redis.set(key, b"stale")

    complete_past_concerts()

    assert [key for key in keys if fake_redis.exists(key)] == []


def test_the_worker_runs_it_on_a_schedule():
    assert "app.tasks.maintenance.complete_past_concerts" in {e["task"] for e in celery_app.conf.beat_schedule.values()}

import importlib
import sys
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.orm import Session

from app.db.models.events import Concert, DirectSaleCampaign, LotteryCampaign, TicketType
from app.db.session import engine

# ───────────────────────────────────────────────────────────────
# The seed scripts on an empty database, today and a year from now: a date that only works until some
# day makes the script crash, or seeds events nobody can apply for or buy.
# ───────────────────────────────────────────────────────────────


@pytest.fixture
def empty_db():
    """The scripts commit; everything they write is rolled back when the test ends."""
    with engine.connect() as connection:
        transaction = connection.begin()
        with Session(bind=connection, join_transaction_mode="create_savepoint") as db:
            yield db
        transaction.rollback()


@pytest.mark.parametrize("days_from_now", [0, 365])
@pytest.mark.parametrize("script", ["seed", "seed_ja"])
def test_seed_script_opens_sales_whenever_it_runs(empty_db, monkeypatch, script, days_from_now):
    now = datetime.now(timezone.utc) + timedelta(days=days_from_now)

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now

    module = importlib.import_module(f"scripts.{script}")
    # seed_ja takes its helpers from the top-level `seed` module.
    for target in {module, sys.modules.get("seed", module)}:
        monkeypatch.setattr(target, "datetime", Clock)
        monkeypatch.setattr(target, "upload_fixture", lambda filename, subfolder: f"/uploads/{subfolder}/{filename}")
        monkeypatch.setattr(target, "hash_password", lambda password: "hash", raising=False)

    module.seed(empty_db)

    lotteries = (
        empty_db.query(LotteryCampaign, Concert)
        .join(TicketType, LotteryCampaign.ticket_type_id == TicketType.id)
        .join(Concert, TicketType.concert_id == Concert.id)
        .all()
    )
    still_open = [(campaign, concert) for campaign, concert in lotteries if campaign.entry_end_at > now]
    assert (len(still_open), len(lotteries) - len(still_open)) == (12, 9)  # the 9 are ready to draw
    assert all(campaign.entry_end_at < concert.event_datetime for campaign, concert in lotteries)

    direct_sales = (
        empty_db.query(DirectSaleCampaign, Concert)
        .join(TicketType, DirectSaleCampaign.ticket_type_id == TicketType.id)
        .join(Concert, TicketType.concert_id == Concert.id)
        .all()
    )
    assert len(direct_sales) == 6
    assert all(sale.sale_start_at <= now < sale.sale_end_at == concert.event_datetime for sale, concert in direct_sales)

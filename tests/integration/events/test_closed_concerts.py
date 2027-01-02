import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.db.models.events import (
    Concert,
    DirectSaleCampaign,
    LotteryCampaign,
    LotteryEntry,
    LotteryPreference,
    Ticket,
    TicketType,
)
from app.db.models.identity import Users
from app.db.models.marketplace import Payment
from app.exception.common import BadRequestError
from app.services.events.lottery_draw_service import LotteryDrawService
from app.services.marketplace.paypal_capture_service import PaypalCaptureService
from app.utils.tax import with_tax
from main import app
from tests.integration._concurrency import db_session

# ───────────────────────────────────────────────────────────────
# bugs.md #46: nothing may be sold, drawn or paid for once a concert has started or has been
# cancelled, even while its campaigns are still open. Real Postgres, through the API where there is
# a route.
# ───────────────────────────────────────────────────────────────

client = TestClient(app)
PRICE = 100
PAYMENT_SERVICE = "app.services.marketplace.payment_service"
CAPTURE_SERVICE = "app.services.marketplace.paypal_capture_service"


def start_it(concert: Concert) -> None:
    concert.status = "on_sale"
    concert.event_datetime = datetime.now(timezone.utc) - timedelta(minutes=1)


def cancel_it(concert: Concert) -> None:
    concert.status = "cancelled"


def complete_it(concert: Concert) -> None:
    concert.status = "completed"


CLOSED = pytest.mark.parametrize("close_it", [start_it, cancel_it, complete_it])


@pytest.fixture(autouse=True)
def no_celery():
    with patch("app.celery_app.celery_app.send_task") as send_task:
        yield send_task


@pytest.fixture
def show(seed):
    """An upcoming concert with an open direct sale and an open lottery."""
    company = seed.company()
    concert = seed.concert(company.id, seed.venue().id)
    direct = seed.ticket_type(concert.id, sale_method="direct", price=PRICE)
    lottery = seed.ticket_type(concert.id, sale_method="lottery", price=PRICE)
    now = datetime.now(timezone.utc)
    seed.save(DirectSaleCampaign(
        ticket_type_id=direct.id, sale_start_at=now - timedelta(days=1), sale_end_at=now + timedelta(days=90),
    ))
    campaign = seed.save(LotteryCampaign(
        ticket_type_id=lottery.id, entry_start_at=now - timedelta(days=2), entry_end_at=now + timedelta(days=90),
    ))
    return Show(seed, concert, direct, lottery, campaign, seed.user("fan"), seed.user("manager", company.id))


class Show:
    def __init__(self, seed, concert, direct, lottery, campaign, fan, manager):
        self.seed, self.concert, self.direct, self.lottery = seed, concert, direct, lottery
        self.campaign, self.fan, self.manager = campaign, fan, manager

    def close(self, close_it) -> None:
        close_it(self.concert)
        self.seed.db.commit()

    def rank(self) -> None:
        self.seed.save(LotteryPreference(
            concert_id=self.concert.id, user_id=self.fan.id, ticket_type_id=self.lottery.id, rank=1,
        ))

    def buy(self, gateway="mock"):
        return client.post("/tickets/checkout", headers=self.seed.headers(self.fan), json={
            "ticket_type_id": str(self.direct.id), "amount": with_tax(PRICE), "gateway": gateway,
            "simulate_succ": True if gateway == "mock" else None, "idempotency_key": str(uuid.uuid4()),
        })

    def won_ticket(self) -> Ticket:
        return self.seed.save(Ticket(
            ticket_type_id=self.lottery.id, user_id=self.fan.id, status="pending_payment",
            payment_deadline_at=datetime.now(timezone.utc) + timedelta(days=1),
        ))

    def pay_win(self, ticket, gateway="mock"):
        return client.post(f"/tickets/{ticket.id}/checkout", headers=self.seed.headers(self.fan), json={
            "amount": with_tax(PRICE), "gateway": gateway,
            "simulate_succ": True if gateway == "mock" else None, "idempotency_key": str(uuid.uuid4()),
        })

    def tickets(self) -> list[Ticket]:
        with db_session() as db:
            return db.query(Ticket).filter(Ticket.user_id == self.fan.id).all()


@pytest.fixture
def paypal():
    """PayPal answers every create_order with a new order id; captures are recorded, not made."""
    def order(*_, **__):
        return {"id": f"PAYPAL-{uuid.uuid4()}", "links": [{"rel": "approve", "href": "https://paypal.example/a"}]}
    with patch(f"{PAYMENT_SERVICE}.create_order", side_effect=order), patch(f"{CAPTURE_SERVICE}.capture_order") as capture:
        yield capture


@CLOSED
def test_a_direct_sale_ticket_cannot_be_bought(show, close_it):
    show.close(close_it)

    res = show.buy()

    assert (res.status_code, res.json()["code"]) == (400, "not_on_sale")
    assert show.tickets() == []


@pytest.mark.parametrize("close_it, code", [
    (start_it, "entries_closed"), (cancel_it, "campaign_cancelled"), (complete_it, "entries_closed"),
])
def test_a_lottery_cannot_be_entered(show, close_it, code):
    show.rank()
    show.close(close_it)

    res = client.post("/lottery_entries/apply", headers=show.seed.headers(show.fan), json={"campaign_id": str(show.campaign.id)})

    assert (res.status_code, res.json()["code"]) == (400, code)
    with db_session() as db:
        assert db.query(LotteryEntry).filter(LotteryEntry.campaign_id == show.campaign.id).count() == 0


@CLOSED
def test_a_draw_cannot_be_started(show, no_celery, close_it):
    show.close(close_it)

    res = client.put(f"/concerts/lottery-draw/{show.concert.id}", headers=show.seed.headers(show.manager))

    assert (res.status_code, res.json()["code"]) == (400, "concert_closed")
    no_celery.assert_not_called()


@CLOSED
def test_a_draw_queued_before_the_concert_closed_picks_no_winners(show, close_it):
    # The route allowed it, then the concert closed while the task waited in the queue.
    show.rank()
    show.seed.save(LotteryEntry(campaign_id=show.campaign.id, user_id=show.fan.id))
    show.campaign.entry_end_at = datetime.now(timezone.utc) - timedelta(minutes=5)
    show.close(close_it)

    with db_session() as db, pytest.raises(BadRequestError) as refused:
        LotteryDrawService.draw_lottery(db, db.get(Users, show.manager.id), show.concert.id)

    assert refused.value.code == "concert_closed"
    assert show.tickets() == []


@CLOSED
def test_a_lottery_win_cannot_be_paid_for(show, close_it):
    ticket = show.won_ticket()
    show.close(close_it)

    res = show.pay_win(ticket)

    assert (res.status_code, res.json()["code"]) == (400, "concert_closed")
    assert [t.status.value for t in show.tickets()] == ["pending_payment"]


@CLOSED
@pytest.mark.parametrize("sale", ["direct", "lottery"])
def test_an_approved_paypal_payment_is_not_captured(show, paypal, close_it, sale):
    started = show.buy("paypal") if sale == "direct" else show.pay_win(show.won_ticket(), "paypal")
    assert started.status_code == 200, started.text
    [ticket] = show.tickets()
    with db_session() as db:
        pg_order_id = db.query(Payment.pg_order_id).filter(Payment.ticket_id == ticket.id).scalar()
    show.close(close_it)

    with db_session() as db:
        payment = PaypalCaptureService.finalize(db, pg_order_id)
        assert payment.status.value == "failed"

    paypal.assert_not_called()  # no money moves
    with db_session() as db:
        assert db.get(Ticket, ticket.id).status.value != "paid"
        assert db.get(TicketType, show.direct.id).sold_quantity == 0


def test_an_upcoming_concert_still_sells(show):
    # Guard: the same scenario, left open.
    assert show.buy().status_code == 200

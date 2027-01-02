import uuid
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.db.models.analytics import FactFanActivity, FactLotteryConversion, FactSalesByConcert
from app.db.models.events import DirectSaleCampaign, LotteryCampaign, LotteryPreference
from app.db.models.shared import DomainEvent
from app.schema.events import LotteryEntryApply
from app.services.analytics import etl as etl_module
from app.services.analytics.domain_events import DomainEvents
from app.services.analytics.etl import AnalyticsEtl
from app.services.events.lottery_draw_service import LotteryDrawService
from app.services.events.lottery_entry_service import LotteryEntryService
from app.utils.tax import with_tax
from main import app
from tests.integration._concurrency import db_session, run_concurrently
from tests.integration.events.test_lottery_concurrency import build_drawable_concert, cleanup_concert_scenario

# ───────────────────────────────────────────────────────────────
# The analytics pipeline: business changes write domain_events in their own transaction (the
# outbox), AnalyticsEtl applies them to the analytics.fact_* tables exactly once, and
# GET /analytics/concerts/{id} reads the facts with company scoping.
# ───────────────────────────────────────────────────────────────

client = TestClient(app)


def events_for(aggregate_ids) -> list[DomainEvent]:
    ids = [uuid.UUID(str(i)) for i in aggregate_ids]
    with db_session() as db:
        return db.query(DomainEvent).filter(DomainEvent.aggregate_id.in_(ids)).order_by(DomainEvent.id).all()


def add_event(event_type, payload, occurred_at=None) -> int:
    with db_session() as db:
        event = DomainEvent(event_type=event_type, aggregate_id=uuid.uuid4(), payload=payload,
                            occurred_at=occurred_at or datetime.now(timezone.utc))
        db.add(event)
        db.commit()
        return event.id


def run_etl() -> int:
    with db_session() as db:
        return AnalyticsEtl.run(db)


def sales(concert_id):
    with db_session() as db:
        return {(r.day, r.sale_method): (r.tickets_sold, r.revenue)
                for r in db.query(FactSalesByConcert).filter(FactSalesByConcert.concert_id == concert_id)}


def funnel(concert_id):
    with db_session() as db:
        row = db.get(FactLotteryConversion, concert_id)
        return (row.entries, row.wins, row.losses, row.paid_wins) if row else None


def fan_day(user_id, day):
    with db_session() as db:
        row = db.get(FactFanActivity, (user_id, day))
        return (row.tickets_bought, row.lottery_entries, row.orders, row.spend) if row else None


def ticket_paid(concert_id, user_id, amount=5500, sale_method="direct", occurred_at=None) -> int:
    return add_event("ticket.paid", {"user_id": str(user_id), "concert_id": str(concert_id), "ticket_type_id": str(uuid.uuid4()),
                                     "sale_method": sale_method, "amount": amount}, occurred_at)


# ─── the outbox: written with the business change, or not at all ─

@pytest.fixture
def direct_sale(seed):
    company = seed.company()
    concert = seed.concert(company.id, seed.venue().id)
    tier = seed.ticket_type(concert.id, sale_method="direct", price=5000.0)
    now = datetime.now(timezone.utc)
    seed.save(DirectSaleCampaign(ticket_type_id=tier.id, sale_start_at=now - timedelta(days=1), sale_end_at=now + timedelta(days=1)))
    return {"seed": seed, "company": company, "concert": concert, "tier": tier}


def buy(world, fan, succeed=True):
    payload = {"ticket_type_id": str(world["tier"].id), "amount": with_tax(5000.0), "gateway": "mock",
               "simulate_succ": succeed, "idempotency_key": str(uuid.uuid4())}
    with patch("app.celery_app.celery_app.send_task"):
        res = client.post("/tickets/checkout", json=payload, headers=world["seed"].headers(fan))
    assert res.status_code == 200, res.json()
    return res.json()


def test_a_paid_ticket_writes_one_event_with_what_the_facts_need(direct_sale):
    fan = direct_sale["seed"].user("fan")
    ticket = buy(direct_sale, fan)

    [event] = events_for([ticket["id"]])
    assert event.event_type == "ticket.paid"
    assert event.payload == {"user_id": str(fan.id), "concert_id": str(direct_sale["concert"].id),
                             "ticket_type_id": str(direct_sale["tier"].id), "sale_method": "direct",
                             "amount": with_tax(5000.0)}
    assert event.processed_at is None


def test_a_declined_payment_writes_no_event(direct_sale):
    ticket = buy(direct_sale, direct_sale["seed"].user("fan"), succeed=False)
    assert events_for([ticket["id"]]) == []


PAYMENT_SERVICE = "app.services.marketplace.payment_service"
CAPTURE_SERVICE = "app.services.marketplace.paypal_capture_service"
CAPTURED = {"status": "COMPLETED", "purchase_units": [{"payments": {"captures": [{"id": "CAPTURE-1", "status": "COMPLETED"}]}}]}
DECLINED = {"status": "COMPLETED", "purchase_units": [{"payments": {"captures": [{"id": "CAPTURE-1", "status": "DECLINED"}]}}]}


def paypal_order(pg_order_id):
    return patch(f"{PAYMENT_SERVICE}.create_order",
                 return_value={"id": pg_order_id, "links": [{"rel": "approve", "href": "https://paypal.example/approve"}]})


def capture(world, fan, pg_order_id, response=CAPTURED):
    with patch(f"{CAPTURE_SERVICE}.capture_order", return_value=response), \
         patch("app.celery_app.celery_app.send_task"):
        return client.post(f"/payment/paypal/capture/{pg_order_id}", headers=world["seed"].headers(fan))


def test_a_paypal_capture_writes_one_ticket_paid_event(direct_sale):
    fan = direct_sale["seed"].user("fan")
    pg_order_id = f"PAYPAL-{uuid.uuid4()}"
    payload = {"ticket_type_id": str(direct_sale["tier"].id), "amount": with_tax(5000.0), "gateway": "paypal",
               "simulate_succ": None, "idempotency_key": str(uuid.uuid4())}
    with paypal_order(pg_order_id):
        ticket = client.post("/tickets/checkout", json=payload, headers=direct_sale["seed"].headers(fan)).json()
    assert events_for([ticket["id"]]) == []  # pending: nothing sold yet

    assert capture(direct_sale, fan, pg_order_id).json()["status"] == "success"
    capture(direct_sale, fan, pg_order_id)  # a second capture (e.g. the webhook) finds nothing pending

    [event] = events_for([ticket["id"]])
    assert event.event_type == "ticket.paid"
    assert event.payload == {"user_id": str(fan.id), "concert_id": str(direct_sale["concert"].id),
                             "ticket_type_id": str(direct_sale["tier"].id), "sale_method": "direct",
                             "amount": with_tax(5000.0)}


def test_a_declined_paypal_capture_writes_no_event(direct_sale):
    fan = direct_sale["seed"].user("fan")
    pg_order_id = f"PAYPAL-{uuid.uuid4()}"
    payload = {"ticket_type_id": str(direct_sale["tier"].id), "amount": with_tax(5000.0), "gateway": "paypal",
               "simulate_succ": None, "idempotency_key": str(uuid.uuid4())}
    with paypal_order(pg_order_id):
        ticket = client.post("/tickets/checkout", json=payload, headers=direct_sale["seed"].headers(fan)).json()

    assert capture(direct_sale, fan, pg_order_id, DECLINED).json()["status"] == "failed"
    assert events_for([ticket["id"]]) == []


@pytest.fixture
def lottery_win():
    from tests.integration.events.test_won_ticket_checkout import Scenario
    s = Scenario()
    fan = s.fan()
    ticket_type = s.ticket_type(sold_quantity=1)
    yield {"scenario": s, "fan": fan, "ticket_type": ticket_type, "ticket": s.won_ticket(fan.id, ticket_type.id)}
    s.cleanup()


def finalize_lottery_paypal(lottery_win, past_deadline=False):
    from app.services.marketplace.paypal_capture_service import PaypalCaptureService
    from tests.integration.events.test_won_ticket_checkout import move_deadline_into_the_past, start_paypal_payment
    fan, ticket = lottery_win["fan"], lottery_win["ticket"]
    pg_order_id = f"PAYPAL-{uuid.uuid4()}"
    start_paypal_payment(fan.id, ticket.id, pg_order_id)
    if past_deadline:
        move_deadline_into_the_past(ticket.id)
    with patch(f"{CAPTURE_SERVICE}.capture_order", return_value=CAPTURED), db_session() as db:
        return PaypalCaptureService.finalize(db, pg_order_id)


def test_a_paypal_capture_of_a_lottery_win_writes_a_lottery_ticket_paid_event(lottery_win):
    from tests.integration.events.test_won_ticket_checkout import AMOUNT
    assert finalize_lottery_paypal(lottery_win) is not None

    [event] = events_for([lottery_win["ticket"].id])
    assert event.event_type == "ticket.paid"
    assert event.payload["sale_method"] == "lottery"
    assert event.payload["amount"] == AMOUNT
    assert event.payload["concert_id"] == str(lottery_win["ticket_type"].concert_id)


def test_a_paypal_capture_after_the_deadline_writes_no_event(lottery_win):
    assert finalize_lottery_paypal(lottery_win, past_deadline=True) is None
    assert events_for([lottery_win["ticket"].id]) == []


@pytest.fixture
def merch(seed):
    return {"seed": seed, "product": seed.product(seed.category().id, price=1000.0, quantity=50),
            "fan": seed.user("fan")}


def order_checkout(world, gateway="mock"):
    seed, fan, product = world["seed"], world["fan"], world["product"]
    headers = seed.headers(fan)
    assert client.post("/cart/add_cart", json={"product_id": str(product.id), "quantity": 1}, headers=headers).status_code == 200
    payload = {"amount": with_tax(product.price), "shipping_address_id": str(seed.address(fan.id).id),
               "gateway": gateway, "simulate_succ": True if gateway == "mock" else None,
               "idempotency_key": str(uuid.uuid4())}
    with patch("app.celery_app.celery_app.send_task"):
        res = client.post("/order/checkout", json=payload, headers=headers)
    assert res.status_code == 200, res.json()
    return res.json()


def test_a_mock_order_writes_one_order_confirmed_event(merch):
    order = order_checkout(merch)

    [event] = events_for([order["id"]])
    assert event.event_type == "order.confirmed"
    assert event.payload == {"user_id": str(merch["fan"].id), "amount": with_tax(1000.0)}


def test_a_paypal_order_capture_writes_one_order_confirmed_event(merch):
    pg_order_id = f"PAYPAL-{uuid.uuid4()}"
    with paypal_order(pg_order_id):
        order = order_checkout(merch, gateway="paypal")
    assert events_for([order["id"]]) == []  # pending: not confirmed yet

    assert capture(merch, merch["fan"], pg_order_id).json()["status"] == "success"
    capture(merch, merch["fan"], pg_order_id)

    [event] = events_for([order["id"]])
    assert event.event_type == "order.confirmed"
    assert event.payload == {"user_id": str(merch["fan"].id), "amount": with_tax(1000.0)}


def test_an_event_is_rolled_back_with_its_transaction(direct_sale):
    entry_like = type("E", (), {"id": uuid.uuid4(), "user_id": uuid.uuid4(), "campaign_id": uuid.uuid4()})()
    with db_session() as db:
        DomainEvents.lottery_entry_created(db, entry_like, uuid.uuid4())
        db.flush()
        db.rollback()
    assert events_for([entry_like.id]) == []


def test_applying_and_drawing_a_lottery_write_entry_events():
    admin, company, venue, concert, tier, campaign, fan_ids = build_drawable_concert(total_quantity=2, entrant_count=3)
    try:
        # One more fan applies through the service, while the campaign is still open.
        now = datetime.now(timezone.utc)
        from tests.integration.events.test_lottery_concurrency import create_fan
        fan = create_fan()
        fan_ids.append(fan.id)
        with db_session() as db:
            c = db.get(LotteryCampaign, campaign.id)
            c.entry_end_at = now + timedelta(hours=1)
            db.add(LotteryPreference(concert_id=concert.id, user_id=fan.id, ticket_type_id=tier.id, rank=1))
            db.commit()
        with db_session() as db:
            entry = LotteryEntryService.apply_to_lottery(db, LotteryEntryApply(campaign_id=campaign.id), fan)
            db.commit()
            entry_id = entry.id
        [created] = events_for([entry_id])
        assert created.event_type == "lottery.entry_created"
        assert created.payload["concert_id"] == str(concert.id)

        with db_session() as db:
            db.get(LotteryCampaign, campaign.id).entry_end_at = now - timedelta(minutes=1)
            db.commit()
        with db_session() as db:
            LotteryDrawService.draw_lottery(db, admin, concert.id)
        with db_session() as db:
            decided = db.query(DomainEvent).filter(DomainEvent.event_type == "lottery.entry_decided",
                                                   DomainEvent.payload["concert_id"].astext == str(concert.id)).all()
        assert sorted(e.payload["result"] for e in decided) == ["lost", "lost", "won", "won"]
    finally:
        cleanup_concert_scenario(company.id, venue.id, fan_ids + [admin.id])


# ─── the ETL ───────────────────────────────────────────────────

def test_the_etl_turns_events_into_facts():
    concert, fan, other_fan = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    when = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)  # 12:00 in Tokyo
    day = date(2026, 12, 1)
    ticket_paid(concert, fan, 5500, "direct", when)
    ticket_paid(concert, other_fan, 5500, "direct", when)
    ticket_paid(concert, fan, 8800, "lottery", when)
    add_event("lottery.entry_created", {"user_id": str(fan), "campaign_id": "c", "concert_id": str(concert)}, when)
    add_event("lottery.entry_created", {"user_id": str(other_fan), "campaign_id": "c", "concert_id": str(concert)}, when)
    add_event("lottery.entry_decided", {"user_id": str(fan), "campaign_id": "c", "concert_id": str(concert), "result": "won"}, when)
    add_event("lottery.entry_decided", {"user_id": str(other_fan), "campaign_id": "c", "concert_id": str(concert), "result": "lost"}, when)
    add_event("order.confirmed", {"user_id": str(fan), "amount": 3300}, when)

    assert run_etl() >= 8

    assert sales(concert) == {(day, "direct"): (2, 11000), (day, "lottery"): (1, 8800)}
    assert funnel(concert) == (2, 1, 1, 1)                  # entries, wins, losses, paid wins
    assert fan_day(fan, day) == (2, 1, 1, 5500 + 8800 + 3300)  # tickets, entries, orders, spend
    assert fan_day(other_fan, day) == (1, 1, 0, 5500)


def test_days_are_japan_days():
    concert, fan = uuid.uuid4(), uuid.uuid4()
    ticket_paid(concert, fan, 1000, occurred_at=datetime(2026, 12, 7, 14, 59, tzinfo=timezone.utc))  # 23:59 JST, 7th
    ticket_paid(concert, fan, 1000, occurred_at=datetime(2026, 12, 7, 15, 0, tzinfo=timezone.utc))   # 00:00 JST, 8th
    run_etl()
    assert sales(concert) == {(date(2026, 12, 7), "direct"): (1, 1000), (date(2026, 12, 8), "direct"): (1, 1000)}


def test_running_it_again_counts_nothing_twice():
    concert, fan = uuid.uuid4(), uuid.uuid4()
    event_id = ticket_paid(concert, fan)
    run_etl()
    run_etl()
    assert sum(n for n, _ in sales(concert).values()) == 1
    with db_session() as db:
        assert db.get(DomainEvent, event_id).processed_at is not None


def test_concurrent_runs_count_every_event_exactly_once():
    concert = uuid.uuid4()
    for _ in range(300):
        ticket_paid(concert, uuid.uuid4(), 100)

    def small_batches():
        with db_session() as db:
            return AnalyticsEtl.run(db, batch_size=20)

    outcomes = run_concurrently([small_batches] * 4)

    assert all(o.succeeded for o in outcomes), [o.exception for o in outcomes]
    assert sum(n for n, _ in sales(concert).values()) == 300
    assert sum(r for _, r in sales(concert).values()) == 30000


def test_a_failure_mid_batch_leaves_no_partial_facts():
    concert = uuid.uuid4()
    ids = [ticket_paid(concert, uuid.uuid4(), 100) for _ in range(3)]
    real_apply = etl_module.apply_event
    calls = {"n": 0}

    def flaky(db, event):
        if event.id == ids[1]:
            raise RuntimeError("boom")
        calls["n"] += 1
        return real_apply(db, event)

    with patch.object(etl_module, "apply_event", side_effect=flaky):
        with pytest.raises(RuntimeError):
            run_etl()

    assert sales(concert) == {}  # the first event's facts were rolled back with the batch
    with db_session() as db:
        assert all(db.get(DomainEvent, i).processed_at is None for i in ids)
    run_etl()  # and they are picked up again once it works
    assert sum(n for n, _ in sales(concert).values()) == 3


def test_rebuild_reproduces_the_same_facts():
    concert, fan = uuid.uuid4(), uuid.uuid4()
    for amount in (100, 200, 300):
        ticket_paid(concert, fan, amount)
    run_etl()
    before = sales(concert)

    with db_session() as db:
        AnalyticsEtl.rebuild(db)

    assert sales(concert) == before
    with db_session() as db:
        assert db.execute(text("SELECT count(*) FROM domain_events WHERE processed_at IS NULL")).scalar() == 0


def test_an_unknown_event_type_is_marked_processed_and_skipped():
    event_id = add_event("something.new", {"user_id": str(uuid.uuid4())})
    run_etl()
    with db_session() as db:
        assert db.get(DomainEvent, event_id).processed_at is not None


# ─── GET /analytics/concerts/{id} ───────────────────────────────

def test_the_report_reads_the_facts_with_company_scoping(direct_sale):
    seed, concert = direct_sale["seed"], direct_sale["concert"]
    for _ in range(2):
        buy(direct_sale, seed.user("fan"))
    run_etl()
    url = f"/analytics/concerts/{concert.id}"

    own = client.get(url, headers=seed.headers(seed.user("manager", direct_sale["company"].id)))
    assert own.status_code == 200
    body = own.json()
    assert body["tickets_sold"] == 2
    assert body["revenue"] == 2 * with_tax(5000.0)
    assert body["lottery"] == {"entries": 0, "wins": 0, "losses": 0, "paid_wins": 0, "win_rate": None, "payment_rate": None}
    assert client.get(url, headers=seed.headers(seed.user("admin"))).status_code == 200

    other_manager = seed.user("manager", seed.company().id)
    assert client.get(url, headers=seed.headers(other_manager)).status_code == 403
    assert client.get(url, headers=seed.headers(seed.user("fan"))).status_code == 403
    assert client.get(f"/analytics/concerts/{uuid.uuid4()}", headers=seed.headers(seed.user("admin"))).status_code == 404


def test_the_funnel_rates():
    from app.services.analytics.report_service import _ratio
    assert _ratio(1, 4) == 0.25
    assert _ratio(0, 0) is None


def test_the_etl_task_is_registered_and_scheduled():
    from app.celery_app import celery_app
    from app.config.settings import settings
    from app.tasks import analytics

    entry = celery_app.conf.beat_schedule["analytics-etl"]
    assert entry["task"] == analytics.run_etl.name == "app.tasks.analytics.run_etl"
    assert entry["schedule"] == float(settings.ANALYTICS_ETL_INTERVAL_SECONDS)


# ─── coverage of the remaining paths ───────────────────────────

def test_a_mock_payment_of_a_lottery_win_writes_a_lottery_ticket_paid_event(lottery_win):
    from tests.integration.events.test_won_ticket_checkout import AMOUNT, pay
    with patch("app.celery_app.celery_app.send_task"):
        pay(lottery_win["fan"].id, lottery_win["ticket"].id)
    [event] = events_for([lottery_win["ticket"].id])
    assert event.event_type == "ticket.paid"
    assert event.payload == {"user_id": str(lottery_win["fan"].id),
                             "concert_id": str(lottery_win["ticket_type"].concert_id),
                             "ticket_type_id": str(lottery_win["ticket_type"].id),
                             "sale_method": "lottery", "amount": AMOUNT}


def test_a_declined_mock_payment_of_a_lottery_win_writes_no_event(lottery_win):
    from tests.integration.events.test_won_ticket_checkout import pay
    with patch("app.celery_app.celery_app.send_task"):
        pay(lottery_win["fan"].id, lottery_win["ticket"].id, simulate_succ=False)
    assert events_for([lottery_win["ticket"].id]) == []


def test_a_declined_mock_order_writes_no_event(merch):
    seed, fan, product = merch["seed"], merch["fan"], merch["product"]
    headers = seed.headers(fan)
    assert client.post("/cart/add_cart", json={"product_id": str(product.id), "quantity": 1}, headers=headers).status_code == 200
    payload = {"amount": with_tax(product.price), "shipping_address_id": str(seed.address(fan.id).id),
               "gateway": "mock", "simulate_succ": False, "idempotency_key": str(uuid.uuid4())}
    with patch("app.celery_app.celery_app.send_task"):
        client.post("/order/checkout", json=payload, headers=headers)
    with db_session() as db:
        confirmed = db.query(DomainEvent).filter(DomainEvent.event_type == "order.confirmed",
                                                 DomainEvent.payload["user_id"].astext == str(fan.id)).all()
    assert confirmed == []


def test_the_report_gives_each_day_and_method_in_order_with_the_funnel_rates(direct_sale):
    seed, company, concert = direct_sale["seed"], direct_sale["company"], direct_sale["concert"]
    day1 = datetime(2026, 12, 1, 3, 0, tzinfo=timezone.utc)
    day2 = day1 + timedelta(days=1)
    fans = [uuid.uuid4() for _ in range(3)]
    ticket_paid(concert.id, fans[0], 5500, "direct", day2)
    ticket_paid(concert.id, fans[1], 5500, "direct", day1)
    ticket_paid(concert.id, fans[2], 5500, "direct", day1)
    ticket_paid(concert.id, fans[0], 8800, "lottery", day1)
    for fan, result in zip(fans, ["won", "lost", "lost"], strict=True):
        add_event("lottery.entry_created", {"user_id": str(fan), "campaign_id": "c", "concert_id": str(concert.id)}, day1)
        add_event("lottery.entry_decided", {"user_id": str(fan), "campaign_id": "c", "concert_id": str(concert.id), "result": result}, day1)
    run_etl()

    body = client.get(f"/analytics/concerts/{concert.id}", headers=seed.headers(seed.user("manager", company.id))).json()
    assert body["tickets_sold"] == 4
    assert body["revenue"] == 3 * 5500 + 8800
    assert body["by_day"] == [  # by day, then by sale method
        {"day": "2026-12-01", "sale_method": "direct", "tickets_sold": 2, "revenue": 11000},
        {"day": "2026-12-01", "sale_method": "lottery", "tickets_sold": 1, "revenue": 8800},
        {"day": "2026-12-02", "sale_method": "direct", "tickets_sold": 1, "revenue": 5500},
    ]
    assert body["lottery"] == {"entries": 3, "wins": 1, "losses": 2, "paid_wins": 1, "win_rate": 0.3333, "payment_rate": 1.0}


def test_a_viewer_reads_the_report_and_a_deactivated_company_does_not(direct_sale):
    from app.db.models.talent import ManagementCompany
    seed, company, concert = direct_sale["seed"], direct_sale["company"], direct_sale["concert"]
    url = f"/analytics/concerts/{concert.id}"
    viewer = seed.user("manager", company.id, company_role="viewer")
    assert client.get(url, headers=seed.headers(viewer)).status_code == 200

    with db_session() as db:
        db.get(ManagementCompany, company.id).is_active = False
        db.commit()
    refused = client.get(url, headers=seed.headers(seed.user("manager", company.id)))
    assert refused.status_code == 403
    assert refused.json()["code"] == "company_inactive"


def test_a_run_stops_after_its_batch_limit_and_the_next_run_takes_the_rest():
    run_etl()  # the integration DB is shared: start from an empty queue
    concert = uuid.uuid4()
    for _ in range(5):
        ticket_paid(concert, uuid.uuid4(), 100)

    with db_session() as db:
        assert AnalyticsEtl.run(db, batch_size=2, max_batches=2) == 4
    assert sum(n for n, _ in sales(concert).values()) == 4
    assert run_etl() == 1
    assert sum(n for n, _ in sales(concert).values()) == 5


def test_a_draw_that_refuses_writes_no_decided_events():
    from app.exception.common import BadRequestError
    admin, company, venue, concert, tier, campaign, fan_ids = build_drawable_concert(total_quantity=1, entrant_count=2)
    try:
        with db_session() as db:
            db.get(LotteryCampaign, campaign.id).entry_end_at = datetime.now(timezone.utc) + timedelta(hours=1)
            db.commit()
        with db_session() as db, pytest.raises(BadRequestError):
            LotteryDrawService.draw_lottery(db, admin, concert.id)
        with db_session() as db:
            decided = db.query(DomainEvent).filter(DomainEvent.event_type == "lottery.entry_decided",
                                                   DomainEvent.payload["concert_id"].astext == str(concert.id)).all()
        assert decided == []
    finally:
        cleanup_concert_scenario(company.id, venue.id, fan_ids + [admin.id])


def test_the_etl_task_runs_the_etl_and_closes_its_session():
    from app.tasks import analytics
    fake_db = object.__new__(type("S", (), {"close": lambda self: setattr(self, "closed", True)}))
    with patch.object(analytics, "session", return_value=fake_db), \
         patch.object(analytics.AnalyticsEtl, "run", return_value=7) as run:
        assert analytics.run_etl() == 7
    run.assert_called_once_with(fake_db)
    assert fake_db.closed

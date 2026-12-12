import threading
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest

from app.db.models.events import Ticket, TicketType
from app.db.models.marketplace import Payment
from app.exception.checkout import TicketNotPayableError
from app.schema.events.ticket import TicketStatus
from app.schema.events.ticket_type import SaleMethod
from app.schema.marketplace import PaymentStatus
from app.services.events.lottery_expiry_service import LotteryExpiryService, SweepResult
from tests.integration._concurrency import db_session, run_concurrently
from tests.integration.events.test_won_ticket_checkout import (
    Scenario,
    finalize,
    move_deadline_into_the_past,
    pay,
    payments_for,
    reload,
    start_paypal_payment,
)

# ───────────────────────────────────────────────────────────────
# The scheduled sweep that expires unpaid lottery wins past their payment deadline
# (LotteryExpiryService.sweep, run every few minutes by app.tasks.maintenance). Before it, an
# abandoned win kept its seat until the fan came back. Real Postgres, one Session per call.
# ───────────────────────────────────────────────────────────────

LATE = timedelta(minutes=-1)


@pytest.fixture
def scenario():
    s = Scenario()
    yield s
    s.cleanup()


@pytest.fixture(autouse=True)
def no_cache():
    with patch("app.services.events.lottery_expiry_service.CacheInvalidation.delete_cached_concert_detail") as clear:
        yield clear


def sweep():
    with db_session() as db:
        return LotteryExpiryService.sweep(db)


def win(scenario, deadline_delta=LATE, status=TicketStatus.pending_payment, sold_quantity=1):
    fan = scenario.fan()
    ticket_type = scenario.ticket_type(sold_quantity=sold_quantity)
    ticket = scenario.won_ticket(fan.id, ticket_type.id, status=status, deadline_delta=deadline_delta)
    return fan, ticket_type, ticket


def test_an_overdue_win_is_expired_and_its_seat_released(scenario, no_cache):
    _, ticket_type, ticket = win(scenario)

    result = sweep()

    assert result.expired_tickets >= 1
    assert reload(Ticket, ticket.id).status == TicketStatus.expired
    assert reload(TicketType, ticket_type.id).sold_quantity == 0
    no_cache.assert_any_call(ticket_type.concert_id)


def test_running_it_again_releases_nothing_more(scenario):
    _, ticket_type, ticket = win(scenario)
    sweep()

    sweep()

    assert reload(TicketType, ticket_type.id).sold_quantity == 0


@pytest.mark.parametrize("deadline_delta, status", [
    (timedelta(hours=1), TicketStatus.pending_payment),   # not due yet
    (None, TicketStatus.pending_payment),                 # no deadline
    (LATE, TicketStatus.paid),                            # paid in time
])
def test_wins_that_are_not_overdue_and_unpaid_are_left_alone(scenario, deadline_delta, status):
    # Guard
    _, ticket_type, ticket = win(scenario, deadline_delta=deadline_delta, status=status)

    sweep()

    assert reload(Ticket, ticket.id).status == status
    assert reload(TicketType, ticket_type.id).sold_quantity == 1


def test_a_direct_sale_ticket_is_never_touched(scenario):
    # Guard: only lottery wins have a payment deadline to enforce.
    fan = scenario.fan()
    tier = scenario.ticket_type(sale_method=SaleMethod.direct, sold_quantity=1)
    ticket = scenario.won_ticket(fan.id, tier.id, deadline_delta=LATE)

    sweep()

    assert reload(Ticket, ticket.id).status == TicketStatus.pending_payment
    assert reload(TicketType, tier.id).sold_quantity == 1


def test_the_lazy_check_after_the_sweep_does_not_release_the_seat_twice(scenario):
    fan, ticket_type, ticket = win(scenario)
    sweep()

    with pytest.raises(TicketNotPayableError):
        pay(fan.id, ticket.id)

    assert reload(TicketType, ticket_type.id).sold_quantity == 0


def test_a_pending_paypal_payment_on_an_overdue_win_is_cancelled(scenario):
    fan, ticket_type, ticket = win(scenario, deadline_delta=timedelta(days=1))
    start_paypal_payment(fan.id, ticket.id, f"PAYPAL-{uuid.uuid4()}")
    move_deadline_into_the_past(ticket.id)

    result = sweep()

    assert result.cancelled_payments >= 1
    assert [p.status for p in payments_for(ticket.id)] == [PaymentStatus.cancelled]
    assert reload(Ticket, ticket.id).status == TicketStatus.expired
    # A capture arriving afterwards finds nothing pending and never calls PayPal.
    _, capture = finalize(payments_for(ticket.id)[0].pg_order_id)
    capture.assert_not_called()
    assert reload(TicketType, ticket_type.id).sold_quantity == 0


def test_a_payment_left_pending_by_the_late_checkout_path_is_cancelled(scenario):
    # The fan started a PayPal payment, then came back after the deadline and tried the mock
    # gateway: checkout_won_ticket expires the ticket but doesn't touch the PayPal payment.
    fan, ticket_type, ticket = win(scenario, deadline_delta=timedelta(days=1))
    start_paypal_payment(fan.id, ticket.id, f"PAYPAL-{uuid.uuid4()}")
    move_deadline_into_the_past(ticket.id)
    with pytest.raises(TicketNotPayableError):
        pay(fan.id, ticket.id)
    assert [p.status for p in payments_for(ticket.id)] == [PaymentStatus.pending]

    sweep()

    assert [p.status for p in payments_for(ticket.id)] == [PaymentStatus.cancelled]
    assert reload(TicketType, ticket_type.id).sold_quantity == 0


def test_a_win_whose_payment_is_being_captured_is_skipped_until_the_next_run(scenario):
    fan, ticket_type, ticket = win(scenario, deadline_delta=timedelta(days=1))
    start_paypal_payment(fan.id, ticket.id, f"PAYPAL-{uuid.uuid4()}")
    move_deadline_into_the_past(ticket.id)
    locked, release = threading.Event(), threading.Event()

    def hold_the_payment_lock():  # stands in for a capture in progress
        with db_session() as db:
            db.query(Payment).filter(Payment.ticket_id == ticket.id).with_for_update().all()
            locked.set()
            release.wait(10)
            db.rollback()

    holder = threading.Thread(target=hold_the_payment_lock)
    holder.start()
    try:
        assert locked.wait(10)
        result = sweep()  # must not block on the lock
        assert result.skipped_tickets >= 1
        assert reload(Ticket, ticket.id).status == TicketStatus.pending_payment
    finally:
        release.set()
        holder.join()

    sweep()

    assert reload(Ticket, ticket.id).status == TicketStatus.expired
    assert reload(TicketType, ticket_type.id).sold_quantity == 0


@pytest.mark.parametrize("handled_meanwhile", ["expired by a late payment", "paid in time"])
def test_a_ticket_handled_after_the_candidate_query_is_rechecked_under_the_lock(scenario, handled_meanwhile):
    # The sweep picks its candidates without locks; by the time it locks a ticket, another path
    # may already have expired or paid it. It must re-check, or the seat is released twice.
    fan, ticket_type, ticket = win(scenario)
    if handled_meanwhile == "expired by a late payment":
        with pytest.raises(TicketNotPayableError):
            pay(fan.id, ticket.id)
        seats = 0
    else:
        with db_session() as db:
            db.get(Ticket, ticket.id).status = TicketStatus.paid
            db.commit()
        seats = 1

    with db_session() as db:
        result = SweepResult()
        expired = LotteryExpiryService._expire_one(db, ticket.id, datetime.now(timezone.utc), result)

    assert expired is False
    assert reload(TicketType, ticket_type.id).sold_quantity == seats


def test_the_sweep_racing_late_payments_releases_the_seat_once(scenario):
    fan, ticket_type, ticket = win(scenario)

    def late_pay():
        try:
            pay(fan.id, ticket.id)
        except TicketNotPayableError:
            pass

    outcomes = run_concurrently([sweep, late_pay, sweep, late_pay])

    assert all(o.succeeded for o in outcomes), [o.exception for o in outcomes]
    assert reload(Ticket, ticket.id).status == TicketStatus.expired
    assert reload(TicketType, ticket_type.id).sold_quantity == 0


def test_the_celery_task_runs_the_sweep_and_closes_its_session():
    from app.tasks import maintenance

    fake_db = object.__new__(type("S", (), {"close": lambda self: setattr(self, "closed", True)}))
    with patch.object(maintenance, "session", return_value=fake_db), \
         patch.object(maintenance.LotteryExpiryService, "sweep") as run:
        run.return_value.expired_tickets, run.return_value.cancelled_payments, run.return_value.skipped_tickets = 2, 1, 0
        assert maintenance.expire_unpaid_lottery_wins() == {"expired_tickets": 2, "cancelled_payments": 1, "skipped_tickets": 0}
    run.assert_called_once_with(fake_db)
    assert fake_db.closed


def test_the_sweep_is_scheduled_by_beat():
    from app.celery_app import celery_app
    from app.config.settings import settings

    entry = celery_app.conf.beat_schedule["expire-unpaid-lottery-wins"]
    assert entry["task"] == "app.tasks.maintenance.expire_unpaid_lottery_wins"
    assert entry["schedule"] == float(settings.LOTTERY_SWEEP_INTERVAL_SECONDS)
    assert "app.tasks.maintenance" in celery_app.conf.include


def test_a_run_takes_the_oldest_deadlines_first_and_the_next_run_takes_the_rest(scenario):
    sweep()  # the integration DB is shared: start with nothing overdue
    tier = scenario.ticket_type(sold_quantity=3)
    newest, oldest, middle = [scenario.won_ticket(scenario.fan().id, tier.id, deadline_delta=timedelta(hours=-h))
                              for h in (1, 3, 2)]

    with db_session() as db:
        result = LotteryExpiryService.sweep(db, batch_size=2)
    assert result.expired_tickets == 2
    assert [reload(Ticket, t.id).status for t in (oldest, middle, newest)] == [
        TicketStatus.expired, TicketStatus.expired, TicketStatus.pending_payment]
    assert reload(TicketType, tier.id).sold_quantity == 1

    sweep()
    assert reload(Ticket, newest.id).status == TicketStatus.expired
    assert reload(TicketType, tier.id).sold_quantity == 0


def test_a_cache_failure_does_not_stop_the_sweep(scenario, no_cache):
    no_cache.side_effect = RuntimeError("redis is down")
    _, ticket_type, ticket = win(scenario)
    result = sweep()
    assert result.expired_tickets >= 1
    assert reload(Ticket, ticket.id).status == TicketStatus.expired
    assert reload(TicketType, ticket_type.id).sold_quantity == 0


def test_one_run_clears_the_cached_page_of_every_concert_it_touched(scenario, no_cache):
    other = Scenario()
    try:
        _, first, _ = win(scenario)
        _, second, _ = win(other)
        sweep()
        no_cache.assert_any_call(first.concert_id)
        no_cache.assert_any_call(second.concert_id)
    finally:
        other.cleanup()


def test_an_expired_win_never_counts_as_paid_in_analytics(scenario):
    from app.db.models.shared import DomainEvent
    fan, _, ticket = win(scenario)
    sweep()
    with pytest.raises(TicketNotPayableError):
        pay(fan.id, ticket.id)
    with db_session() as db:
        assert db.query(DomainEvent).filter(DomainEvent.aggregate_id == ticket.id).all() == []

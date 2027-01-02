import logging
import uuid
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import pytest
from sqlalchemy import text

from app.db.models.events import Ticket, TicketType
from app.db.models.marketplace import Order, Payment, Product, ShippingStatus
from app.db.models.shared import DomainEvent, Notification
from app.exception.checkout import PaymentInProgressError
from app.services.events.lottery_expiry_service import LotteryExpiryService
from app.services.marketplace.payment_goods import PaymentGoods
from app.services.marketplace.paypal_capture_service import PaypalAnswer, PaypalCaptureService, PaypalOutcome
from tests.integration._concurrency import db_session, run_concurrently
from tests.integration.marketplace._paypal import FakePaypal, Shop, open_connections, run_job

# ───────────────────────────────────────────────────────────────
# PayPal payments that are charged but never confirmed (bugs.md #8, #30), over real HTTP + Postgres
# with a PayPal that keeps its own books (_paypal.py). Plan: docs/plans/paypal-reconciliation.md.
#
# The classes follow the payment: 1 claim, 2 ask, 3 settle, each called directly; 4 all three over
# HTTP; 5 reconcile; 6 checkout. test_paypal_crashes.py then compares PayPal's books with ours.
# ───────────────────────────────────────────────────────────────

KINDS = ["ticket", "order", "win"]


@pytest.fixture
def paypal():
    with FakePaypal().running() as fake:
        yield fake


@pytest.fixture
def shop(seed, paypal):
    return Shop(seed, paypal)


def rows_can_be_locked(shop):
    """Another connection can lock the payments, the tiers and the product right now."""
    with db_session() as db:
        for sql, params in [
            ("SELECT id FROM payment WHERE user_id = :id FOR UPDATE NOWAIT", {"id": shop.fan_id}),
            ("SELECT id FROM ticket_types WHERE id IN (:a, :b) FOR UPDATE NOWAIT", {"a": shop.direct_id, "b": shop.lottery_id}),
            ("SELECT id FROM products WHERE id = :id FOR UPDATE NOWAIT", {"id": shop.product_id}),
            ("SELECT id FROM users WHERE id = :id FOR UPDATE NOWAIT", {"id": shop.fan_id}),
        ]:
            db.execute(text(sql), params)
        db.rollback()


@pytest.fixture
def watch(shop, paypal):
    """watch() starts checking, each time PayPal is asked, that every row can be locked by someone
    else. Returns a list that collects how many connections were in use."""
    shop.fan_id = shop.fan.id
    shop._release_connection()

    def start():
        seen = []

        def look():
            seen.append(open_connections())
            rows_can_be_locked(shop)
        paypal.while_waiting = look
        return seen
    return start


# ─── 1. claim ──────────────────────────────────────────────────

def claim(shop, pg_order_id, fan=None):
    """Claim in a session of its own. Returns (status of the payment handed back, id to capture with)."""
    with db_session() as db:
        result = PaypalCaptureService._claim(db, pg_order_id, (fan or shop.fan).id)
        shop._release_connection()
        if result.payment_id:
            assert open_connections() == 0, "the claim is over, but its transaction is still open"
        return result.payment and result.payment.status.value, result.payment_id


class TestClaim:

    @pytest.mark.parametrize("kind", KINDS)
    def test_it_reserves_the_goods_and_marks_the_payment(self, shop, kind):
        pg_order_id = shop.start(kind)
        assert claim(shop, pg_order_id) == (None, shop.payment(pg_order_id).id)
        assert shop.payment(pg_order_id).capture_in_progress
        assert shop.reserved(kind)

    def test_cached_pages_show_the_reserved_stock(self, shop):
        pg_order_id = shop.order()
        with patch.object(PaymentGoods, "clear_caches") as clear:
            claim(shop, pg_order_id)
        clear.assert_called_once()

    def test_a_second_claim_gets_the_payment_but_not_the_right_to_capture(self, shop):
        pg_order_id = shop.order()
        claim(shop, pg_order_id)
        assert claim(shop, pg_order_id) == ("pending", None)
        assert shop.stock() == 8

    def test_claims_at_the_same_time_grant_one(self, shop):
        pg_order_id = shop.order()

        def race():
            with db_session() as db:
                return PaypalCaptureService._claim(db, pg_order_id, None).payment_id
        outcomes = run_concurrently([race] * 5)
        assert all(outcome.succeeded for outcome in outcomes), outcomes
        assert len([outcome for outcome in outcomes if outcome.result]) == 1
        assert shop.stock() == 8

    @pytest.mark.parametrize("kind, after", [("ticket", "cancelled"), ("order", "cancelled")])
    def test_goods_that_are_gone_fail_the_payment(self, shop, kind, after):
        pg_order_id = shop.start(kind)
        with db_session() as db:
            db.get(TicketType, shop.direct_id).sold_quantity = 100
            db.get(Product, shop.product_id).quantity = 1
            db.commit()
        assert claim(shop, pg_order_id) == ("failed", None)
        assert (shop.paid_for(pg_order_id), shop.seats_taken(), shop.stock()) == (after, 100, 1)

    def test_an_overdue_win_is_expired_instead(self, shop):
        pg_order_id = shop.start("win")
        with db_session() as db:
            db.get(Ticket, shop.payment(pg_order_id).ticket_id).payment_deadline_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()
        assert claim(shop, pg_order_id) == (None, None)
        assert (shop.payment(pg_order_id).status.value, shop.paid_for(pg_order_id)) == ("cancelled", "expired")
        assert shop.seats_taken(lottery=True) == 0

    def test_someone_elses_finished_or_unknown_payment_is_nothing_to_claim(self, seed, shop):
        pg_order_id = shop.order()
        assert claim(shop, pg_order_id, seed.user("fan")) == (None, None)
        assert claim(shop, "PAYPAL-UNKNOWN") == (None, None)
        shop.cancel(pg_order_id)
        assert claim(shop, pg_order_id) == (None, None)
        assert shop.stock() == 10

    def test_only_one_payment_of_a_win_can_be_claimed(self, shop):
        ticket_id = shop.win()
        first, second = shop.pay_win(ticket_id), shop.pay_win(ticket_id)
        claim(shop, first)
        with pytest.raises(PaymentInProgressError):
            claim(shop, second)


# ─── 2. ask ────────────────────────────────────────────────────

class TestAsk:
    """No database: only what PayPal does, and what we make of it."""

    @pytest.fixture
    def approved(self, paypal):
        paypal.orders["ORDER-1"] = {"status": "APPROVED", "amount": "1100", "capture": None}
        return uuid.uuid4()

    @pytest.mark.parametrize("paypal_does, outcome", [
        (None, "paid"), ("hold", "held"),
        ("INSTRUMENT_DECLINED", "failed"), ("TRANSACTION_REFUSED", "failed"),
        ("ORDER_NOT_APPROVED", "not_approved"), ("PAYER_ACTION_REQUIRED", "not_approved"),
        ("lost", "unknown"), ("timeout", "unknown"), (500, "unknown"), (401, "unknown"), (429, "unknown"),
        ("SOME_NEW_ISSUE", "unknown"),
    ])
    def test_every_reply_becomes_an_answer(self, paypal, approved, paypal_does, outcome):
        paypal.next_capture = paypal_does
        answer = PaypalCaptureService._ask_for_money("ORDER-1", approved)
        assert answer.outcome.value == outcome
        assert (answer.capture_id is not None) == (outcome in ("paid", "held"))

    def test_the_request_id_is_the_payment_id(self, paypal, approved):
        PaypalCaptureService._ask_for_money("ORDER-1", approved)
        assert paypal.captures == [("ORDER-1", str(approved))]

    def test_already_captured_is_looked_up(self, paypal, approved):
        paypal.capture_outside_our_app("ORDER-1")
        assert PaypalCaptureService._ask_for_money("ORDER-1", approved).outcome == PaypalOutcome.paid
        assert paypal.lookups == ["ORDER-1"]

    def test_already_captured_but_the_lookup_fails_is_unknown(self, paypal, approved):
        paypal.capture_outside_our_app("ORDER-1")
        paypal.while_waiting = lambda: setattr(paypal, "down", True)  # between the two calls
        assert PaypalCaptureService._ask_for_money("ORDER-1", approved).outcome == PaypalOutcome.unknown


# ─── 3. settle ─────────────────────────────────────────────────

def settle(pg_order_id, payment_id, outcome, capture_id="CAPTURE-1"):
    with db_session() as db:
        payment = PaypalCaptureService._settle(db, payment_id, PaypalAnswer(outcome, capture_id))
        return payment and payment.status.value


@pytest.fixture
def claimed(shop):
    """Start a payment of the given kind and leave it claimed, without an answer."""
    def start(kind):
        pg_order_id = shop.start(kind)
        return pg_order_id, shop.claim_by_hand(pg_order_id)
    return start


class TestSettle:

    def test_a_paid_order_gets_every_effect_exactly_once(self, shop, claimed):
        pg_order_id, payment_id = claimed("order")
        for _ in range(3):
            assert settle(pg_order_id, payment_id, PaypalOutcome.paid) == "success"

        payment = shop.payment(pg_order_id)
        assert (payment.is_paid, payment.pg_payment_id) == (True, "CAPTURE-1")
        assert (shop.stock(), shop.cart_size()) == (8, 0)
        with db_session() as db:
            assert db.get(Order, payment.order_id).status.value == "confirmed"
            assert db.query(ShippingStatus).filter(ShippingStatus.order_id == payment.order_id).one().status.value == "pending"
            assert db.query(Notification).filter(Notification.order_id == payment.order_id).count() == 1
            assert db.query(DomainEvent).filter(DomainEvent.aggregate_id == payment.order_id).count() == 1

    @pytest.mark.parametrize("kind, notice", [("ticket", "ticket_confirmation"), ("win", "lottery_payment_confirmation")])
    def test_a_paid_ticket_gets_every_effect_exactly_once(self, shop, claimed, kind, notice):
        pg_order_id, payment_id = claimed(kind)
        for _ in range(3):
            assert settle(pg_order_id, payment_id, PaypalOutcome.paid) == "success"

        ticket_id = shop.payment(pg_order_id).ticket_id
        assert (shop.seats_taken(), shop.seats_taken(lottery=True)) == (1 if kind == "ticket" else 0, 1)
        with db_session() as db:
            ticket = db.get(Ticket, ticket_id)
            assert (ticket.status.value, ticket.payment_id) == ("paid", payment_id)
            assert [n.type.value for n in db.query(Notification).filter(Notification.ticket_id == ticket_id)] == [notice]
            assert db.query(DomainEvent).filter(DomainEvent.aggregate_id == ticket_id).count() == 1

    @pytest.mark.parametrize("kind", KINDS)
    def test_a_failed_payment_gives_the_goods_back_exactly_once(self, shop, claimed, kind):
        pg_order_id, payment_id = claimed(kind)
        for _ in range(3):
            assert settle(pg_order_id, payment_id, PaypalOutcome.failed, None) == "failed"
        assert (shop.seats_taken(), shop.seats_taken(lottery=True), shop.stock()) == (0, 1, 10)

    def test_a_held_payment_keeps_its_reservation_and_leaves_the_cart(self, shop, claimed):
        pg_order_id, payment_id = claimed("order")
        assert settle(pg_order_id, payment_id, PaypalOutcome.held) == "pending"
        payment = shop.payment(pg_order_id)
        assert (payment.capture_in_progress, payment.pg_payment_id) == (True, "CAPTURE-1")
        assert (shop.stock(), shop.cart_size()) == (8, 0)

    @pytest.mark.parametrize("kind", KINDS)
    def test_an_unapproved_payment_gives_the_goods_back_and_can_be_claimed_again(self, shop, claimed, kind):
        pg_order_id, payment_id = claimed(kind)
        assert settle(pg_order_id, payment_id, PaypalOutcome.not_approved, None) == "pending"
        assert (shop.seats_taken(), shop.stock()) == (0, 10)
        assert claim(shop, pg_order_id) == (None, payment_id)

    @pytest.mark.parametrize("outcome", [PaypalOutcome.failed, PaypalOutcome.not_approved])
    def test_cached_pages_show_the_stock_again(self, shop, claimed, outcome):
        pg_order_id, payment_id = claimed("order")
        with patch.object(PaymentGoods, "clear_caches") as clear:
            settle(pg_order_id, payment_id, outcome, None)
        clear.assert_called_once()

    def test_no_answer_changes_nothing(self, shop, claimed):
        pg_order_id, payment_id = claimed("order")
        before = shop.payment(pg_order_id).capture_started_at
        assert settle(pg_order_id, payment_id, PaypalOutcome.unknown, None) == "pending"
        assert shop.payment(pg_order_id).capture_started_at == before
        assert (shop.stock(), shop.cart_size()) == (8, 1)

    def test_opposite_answers_at_once_leave_one_consistent_result(self, shop, claimed):
        pg_order_id, payment_id = claimed("order")
        outcomes = run_concurrently([
            lambda: settle(pg_order_id, payment_id, PaypalOutcome.paid),
            lambda: settle(pg_order_id, payment_id, PaypalOutcome.failed, None),
        ])
        assert len({outcome.result for outcome in outcomes}) == 1, outcomes
        expected = {"success": ("confirmed", 8), "failed": ("cancelled", 10)}[outcomes[0].result]
        assert (shop.paid_for(pg_order_id), shop.stock()) == expected

    def test_money_for_a_payment_we_dont_have_is_reported(self, shop, caplog):
        assert settle(None, uuid.uuid4(), PaypalOutcome.paid, "CAPTURE-88") is None
        assert "CAPTURE-88" in caplog.text

    def test_money_for_a_payment_that_already_ended_is_reported_not_hidden(self, shop, claimed, caplog):
        pg_order_id, payment_id = claimed("order")
        settle(pg_order_id, payment_id, PaypalOutcome.failed, None)
        with caplog.at_level(logging.ERROR):
            assert settle(pg_order_id, payment_id, PaypalOutcome.paid, "CAPTURE-77") == "failed"
        assert "CAPTURE-77" in caplog.text  # staff need it to refund
        assert shop.stock() == 10


# ─── 4. the whole capture, over HTTP ───────────────────────────

class TestCapture:

    @pytest.mark.parametrize("kind", KINDS)
    def test_the_goods_are_reserved_before_paypal_is_asked(self, shop, paypal, kind):
        pg_order_id, seen = shop.start(kind), []
        paypal.while_waiting = lambda: seen.append((shop.reserved(kind), shop.payment(pg_order_id).capture_in_progress))

        assert shop.capture(pg_order_id).json()["status"] == "success"
        assert seen == [(True, True)]
        assert shop.reserved(kind)  # and not taken a second time

    def test_the_last_seat_is_charged_to_one_fan_only(self, seed, paypal):
        shop = Shop(seed, paypal, seats=1)
        late = seed.user("fan")
        first, second = shop.ticket(), shop.ticket(late)
        answers = []
        paypal.while_waiting = lambda: answers.append(shop.capture(second, late).json()["status"]) if not answers else None

        assert shop.capture(first).json()["status"] == "success"
        assert answers == ["failed"]
        assert (paypal.charged(first), paypal.charged(second)) == (1, 0)
        assert shop.seats_taken() == 1

    def test_a_second_request_for_the_same_payment_doesnt_ask_paypal_again(self, shop, paypal):
        pg_order_id, answers = shop.order(), []
        paypal.while_waiting = lambda: answers.append(shop.capture(pg_order_id).json()["status"])

        assert shop.capture(pg_order_id).json()["status"] == "success"
        assert answers == ["pending"]
        assert len(paypal.captures) == 1

    def test_many_requests_at_once_charge_once_and_reserve_once(self, shop, paypal):
        pg_order_id = shop.order()

        def capture():
            with db_session() as db:
                return PaypalCaptureService.finalize(db, pg_order_id)
        outcomes = run_concurrently([capture] * 6)

        assert all(outcome.succeeded for outcome in outcomes), outcomes
        assert paypal.charged(pg_order_id) == 1
        assert shop.stock() == 8

    def test_one_lottery_win_is_never_charged_for_twice(self, shop, paypal):
        # Two approved payments for one win: two tabs, or a second try after giving up on the first.
        ticket_id = shop.win()
        first, second, answers = shop.pay_win(ticket_id), shop.pay_win(ticket_id), []
        paypal.while_waiting = lambda: answers.append(shop.capture(second)) if not answers else None

        assert shop.capture(first).json()["status"] == "success"
        assert (answers[0].status_code, answers[0].json()["code"]) == (409, "payment_in_progress")
        assert shop.capture(second).status_code == 404  # the win is paid for by now
        assert (paypal.charged(first), paypal.charged(second)) == (1, 0)

    def test_another_fans_payment_is_not_found(self, seed, shop, paypal):
        pg_order_id = shop.ticket()
        assert shop.capture(pg_order_id, seed.user("fan")).status_code == 404
        assert paypal.captures == []
        assert shop.seats_taken() == 0

    @pytest.mark.parametrize("kind", KINDS)
    def test_nothing_is_locked_and_no_connection_is_held_while_paypal_answers(self, shop, paypal, kind, watch):
        pg_order_id = shop.start(kind)
        connections = watch()

        assert shop.capture(pg_order_id).json()["status"] == "success"
        assert connections == [0]

    @pytest.mark.parametrize("kind, after", [("ticket", "cancelled"), ("order", "cancelled"), ("win", "pending_payment")])
    def test_a_declined_card_fails_the_payment_and_gives_the_goods_back(self, shop, paypal, kind, after):
        pg_order_id = shop.start(kind)
        paypal.next_capture = "INSTRUMENT_DECLINED"

        response = shop.capture(pg_order_id)

        assert (response.status_code, response.json()["status"]) == (200, "failed")
        assert shop.paid_for(pg_order_id) == after
        assert shop.seats_taken() == 0
        assert shop.stock() == 10
        assert shop.seats_taken(lottery=True) == 1  # the draw's seat is not ours to give back

    @pytest.mark.parametrize("kind", KINDS)
    def test_an_unapproved_payment_can_still_be_approved_and_captured(self, shop, paypal, kind):
        pg_order_id = shop.start(kind)
        paypal.next_capture = "ORDER_NOT_APPROVED"

        response = shop.capture(pg_order_id)

        assert (response.status_code, response.json()["code"]) == (409, "payment_not_approved")
        assert shop.payment(pg_order_id).status.value == "pending"
        assert not shop.payment(pg_order_id).capture_in_progress
        assert (shop.seats_taken(), shop.stock()) == (0, 10)
        assert shop.capture(pg_order_id).json()["status"] == "success"

    @pytest.mark.parametrize("no_answer", ["lost", "timeout", 500, 401, 429, 404, "SOME_NEW_ISSUE"])
    def test_without_a_definite_answer_nothing_is_decided(self, shop, paypal, no_answer):
        pg_order_id = shop.order()
        paypal.next_capture = no_answer

        response = shop.capture(pg_order_id)

        assert (response.status_code, response.json()["status"]) == (200, "pending")
        assert shop.payment(pg_order_id).capture_in_progress
        assert shop.stock() == 8
        assert shop.paid_for(pg_order_id) == "pending"

    def test_paypal_being_down_is_no_answer_either(self, shop, paypal):
        pg_order_id = shop.ticket()
        paypal.down = True
        response = shop.capture(pg_order_id)
        assert (response.status_code, response.json()["status"]) == (200, "pending")
        assert shop.seats_taken() == 1

    def test_an_order_paypal_already_captured_is_looked_up(self, shop, paypal):
        pg_order_id = shop.order()
        paypal.capture_outside_our_app(pg_order_id)

        assert shop.capture(pg_order_id).json()["status"] == "success"
        assert paypal.lookups == [pg_order_id]
        assert paypal.charged(pg_order_id) == 1


# ─── 5. reconcile ──────────────────────────────────────────────

class TestReconcile:

    @pytest.mark.parametrize("kind, after", [("ticket", "paid"), ("order", "confirmed"), ("win", "paid")])
    @pytest.mark.parametrize("who", ["job", "webhook"])
    def test_a_charge_whose_answer_was_lost_is_found(self, shop, paypal, kind, after, who):
        # bugs.md #8: this fan was charged and the payment stayed pending for good.
        pg_order_id = shop.start(kind)
        paypal.next_capture = "lost"
        assert shop.capture(pg_order_id).json()["status"] == "pending"
        assert paypal.charged(pg_order_id) == 1

        if who == "job":
            shop.claimed_minutes_ago(pg_order_id, 3)
            assert run_job() == 1
        else:
            assert shop.webhook("PAYMENT.CAPTURE.COMPLETED", pg_order_id).status_code == 200

        assert shop.payment(pg_order_id).status.value == "success"
        assert shop.paid_for(pg_order_id) == after
        assert shop.reserved(kind)
        assert paypal.charged(pg_order_id) == 1

    def test_a_charge_we_never_even_claimed_is_found_by_the_webhook(self, shop, paypal):
        pg_order_id = shop.order()
        paypal.capture_outside_our_app(pg_order_id)
        assert shop.webhook("PAYMENT.CAPTURE.COMPLETED", pg_order_id).status_code == 200
        assert shop.payment(pg_order_id).status.value == "success"
        assert (shop.stock(), paypal.charged(pg_order_id)) == (8, 1)

    def test_a_fan_who_closed_the_tab_after_approving_is_charged_by_the_webhook(self, shop, paypal):
        pg_order_id = shop.ticket()
        assert shop.webhook("CHECKOUT.ORDER.APPROVED", pg_order_id).status_code == 200
        assert shop.payment(pg_order_id).status.value == "success"

    def test_a_capture_that_never_reached_paypal_is_asked_for_again(self, shop, claimed, paypal):
        pg_order_id, payment_id = claimed("order")
        shop.claimed_minutes_ago(pg_order_id, 30)
        assert run_job() == 1
        assert shop.payment(pg_order_id).status.value == "success"
        assert paypal.captures == [(pg_order_id, str(payment_id))]

    def test_after_an_hour_the_fan_is_not_charged_any_more(self, shop, claimed, paypal):
        pg_order_id, _ = claimed("order")
        shop.claimed_minutes_ago(pg_order_id, 61)
        assert run_job() == 1
        assert (shop.payment(pg_order_id).status.value, shop.paid_for(pg_order_id)) == ("failed", "cancelled")
        assert (shop.stock(), paypal.charged(pg_order_id), paypal.captures) == (10, 0, [])

    def test_a_charge_is_found_however_late(self, shop, paypal):
        pg_order_id = shop.order()
        paypal.next_capture = "lost"
        shop.capture(pg_order_id)
        shop.claimed_minutes_ago(pg_order_id, 60 * 24 * 3)
        assert run_job() == 1
        assert shop.payment(pg_order_id).status.value == "success"

    @pytest.mark.parametrize("decision, status, stock", [("COMPLETED", "success", 8), ("DECLINED", "failed", 10)])
    def test_a_held_capture_is_settled_when_paypal_decides(self, shop, paypal, decision, status, stock):
        pg_order_id = shop.order()
        paypal.next_capture = "hold"
        assert shop.capture(pg_order_id).json()["status"] == "pending"
        shop.claimed_minutes_ago(pg_order_id, 60 * 24)
        assert run_job() == 0  # still deciding, however long it takes
        assert shop.stock() == 8

        paypal.decide_held(pg_order_id, decision)
        assert run_job() == 1
        assert (shop.payment(pg_order_id).status.value, shop.stock()) == (status, stock)

    def test_late_repeated_and_out_of_order_events_change_nothing(self, shop, paypal):
        pg_order_id = shop.order()
        shop.capture(pg_order_id)
        for event in ["PAYMENT.CAPTURE.PENDING", "PAYMENT.CAPTURE.DECLINED", "CHECKOUT.ORDER.APPROVED",
                      "PAYMENT.CAPTURE.COMPLETED", "PAYMENT.CAPTURE.COMPLETED"]:
            assert shop.webhook(event, pg_order_id).status_code == 200
        assert (shop.payment(pg_order_id).status.value, shop.stock(), paypal.charged(pg_order_id)) == ("success", 8, 1)

    def test_nothing_is_locked_and_no_connection_is_held_during_a_lookup(self, shop, watch):
        pg_order_id = shop.order()
        shop.claim_by_hand(pg_order_id)
        shop.claimed_minutes_ago(pg_order_id, 3)
        connections = watch()
        assert run_job() == 1
        assert connections == [0, 0]  # the lookup, then the repeated capture

    def test_with_paypal_down_the_webhook_asks_to_be_called_again(self, shop, claimed, paypal, monkeypatch):
        pg_order_id, _ = claimed("order")
        monkeypatch.setattr("app.router.marketplace.payment.verify_webhook_signature", lambda *_: True)
        paypal.down = True
        response = shop.webhook("PAYMENT.CAPTURE.COMPLETED", pg_order_id)
        assert (response.status_code, response.json()["code"]) == (502, "payment_gateway_unavailable")
        assert shop.payment(pg_order_id).capture_in_progress

    def test_an_unverifiable_webhook_asks_to_be_called_again(self, shop, claimed, paypal):
        pg_order_id, _ = claimed("order")
        paypal.down = True
        assert shop.webhook("PAYMENT.CAPTURE.COMPLETED", pg_order_id).status_code == 502

    def test_an_order_paypal_doesnt_know_is_not_taken_as_unpaid(self, shop, claimed, paypal):
        # It's also what PayPal answers for another app's credentials.
        pg_order_id, _ = claimed("order")
        del paypal.orders[pg_order_id]
        shop.claimed_minutes_ago(pg_order_id, 90)
        assert run_job() == 0
        assert shop.payment(pg_order_id).capture_in_progress


class TestJob:

    def test_a_capture_that_just_started_is_left_to_its_own_request(self, shop, claimed, paypal):
        pg_order_id, _ = claimed("order")
        assert run_job() == 0
        assert paypal.lookups == []

    def test_it_stops_when_paypal_is_down_and_carries_on_next_time(self, seed, shop, claimed, paypal):
        pg_order_id, _ = claimed("order")
        other = seed.user("fan")
        second = shop.ticket(other)
        shop.claim_by_hand(second)
        for waiting in (pg_order_id, second):
            shop.claimed_minutes_ago(waiting, 3)

        paypal.down = True
        assert run_job() == 0
        paypal.down = False
        assert run_job() == 2

    def test_one_broken_payment_doesnt_stop_the_others(self, seed, shop, claimed, paypal, monkeypatch):
        pg_order_id, _ = claimed("order")
        other = seed.user("fan")
        second = shop.ticket(other)
        shop.claim_by_hand(second)
        for waiting in (pg_order_id, second):
            shop.claimed_minutes_ago(waiting, 3)
        real = PaypalCaptureService.reconcile

        def reconcile(db, order_id, now=None):
            if order_id == second:
                raise RuntimeError("bug")
            return real(db, order_id, now)
        monkeypatch.setattr(PaypalCaptureService, "reconcile", staticmethod(reconcile))
        assert run_job() == 1
        assert shop.payment(pg_order_id).status.value == "success"


# ─── whatever else ends a pending payment ──────────────────────
# These set the claim directly, so they don't depend on the capture itself.

class TestOtherPathsRespectAClaim:

    def claim(self, shop, pg_order_id, **values):
        with db_session() as db:
            db.query(Payment).filter(Payment.pg_order_id == pg_order_id).update(
                {"capture_started_at": datetime.now(timezone.utc), **values})
            db.commit()

    @pytest.mark.parametrize("kind", KINDS)
    def test_it_cant_be_cancelled(self, shop, kind):
        pg_order_id = shop.start(kind)
        self.claim(shop, pg_order_id)
        response = shop.cancel(pg_order_id)
        assert (response.status_code, response.json()["code"]) == (409, "payment_in_progress")
        assert shop.payment(pg_order_id).status.value == "pending"

    def test_the_same_concert_cant_be_bought_again(self, shop):
        pg_order_id = shop.ticket()
        self.claim(shop, pg_order_id)
        response = shop.try_ticket()
        assert (response.status_code, response.json()["code"]) == (409, "payment_in_progress")
        assert shop.payment(pg_order_id).status.value == "pending"

    def test_the_same_cart_cant_be_bought_again(self, shop):
        pg_order_id = shop.order()
        self.claim(shop, pg_order_id)
        response = shop.try_order()
        assert (response.status_code, response.json()["code"]) == (409, "payment_in_progress")
        assert shop.payment(pg_order_id).status.value == "pending"

    def test_a_payment_held_for_review_doesnt_close_the_shop(self, shop):
        pg_order_id = shop.order()
        self.claim(shop, pg_order_id, pg_payment_id="CAPTURE-HELD")
        assert shop.try_order().status_code == 200
        assert shop.payment(pg_order_id).status.value == "pending"

    def test_a_win_cant_be_paid_for_again(self, shop):
        ticket_id = shop.win()
        self.claim(shop, shop.pay_win(ticket_id))
        response = shop.try_win(ticket_id)
        assert (response.status_code, response.json()["code"]) == (409, "payment_in_progress")

    def test_the_deadline_sweep_waits_for_paypal(self, shop):
        ticket_id = shop.win()
        pg_order_id = shop.pay_win(ticket_id)
        self.claim(shop, pg_order_id)
        with db_session() as db:
            result = LotteryExpiryService.sweep(db, now=datetime.now(timezone.utc) + timedelta(days=3))
        assert (result.expired_tickets, result.cancelled_payments) == (0, 0)
        assert shop.paid_for(pg_order_id) == "pending_payment"


# ─── 6. checkout (#30) ─────────────────────────────────────────

class TestCheckout:

    def attempt(self, shop, kind):
        if kind == "win":
            return shop.try_win(shop.win())
        if kind == "order":
            shop.fill_cart()
        return shop.try_ticket() if kind == "ticket" else shop.try_order()

    @pytest.mark.parametrize("kind", KINDS)
    def test_nothing_is_locked_and_no_connection_is_held_while_paypal_answers(self, shop, kind, watch):
        connections = watch()
        assert self.attempt(shop, kind).status_code == 200
        assert connections == [0]

    @pytest.mark.parametrize("kind", ["ticket", "order"])
    def test_sold_out_is_answered_without_asking_paypal(self, shop, paypal, kind):
        if kind == "order":
            shop.fill_cart()
        with db_session() as db:
            db.get(TicketType, shop.direct_id).sold_quantity = 100
            db.get(Product, shop.product_id).quantity = 1
            db.commit()
        response = shop.try_ticket() if kind == "ticket" else shop.try_order()
        assert (response.status_code, response.json()["code"]) == (400, "sold_out" if kind == "ticket" else "insufficient_stock")
        assert paypal.creates == []

    def test_an_overdue_win_is_refused_without_asking_paypal(self, shop, paypal):
        ticket_id = shop.win()
        with db_session() as db:
            db.get(Ticket, ticket_id).payment_deadline_at = datetime.now(timezone.utc) - timedelta(minutes=1)
            db.commit()
        response = shop.try_win(ticket_id)
        assert (response.status_code, response.json()["code"]) == (400, "payment_deadline_passed")
        assert paypal.creates == []

    @pytest.mark.parametrize("kind", ["ticket", "order"])
    def test_goods_that_sell_out_while_paypal_answers_are_still_refused(self, shop, paypal, kind):
        def someone_else_buys_the_rest():
            with db_session() as db:
                db.get(TicketType, shop.direct_id).sold_quantity = 100
                db.get(Product, shop.product_id).quantity = 1
                db.commit()
        paypal.while_waiting = someone_else_buys_the_rest
        assert self.attempt(shop, kind).status_code == 400
        with db_session() as db:
            assert db.query(Payment).filter(Payment.user_id == shop.fan.id).count() == 0
            assert db.query(Order).filter(Order.user_id == shop.fan.id).count() == 0
            assert db.query(Ticket).filter(Ticket.user_id == shop.fan.id).count() == 0

    def test_with_paypal_down_the_earlier_attempt_is_still_there(self, shop, paypal):
        pg_order_id = shop.ticket()
        paypal.down = True
        response = shop.try_ticket()
        assert (response.status_code, response.json()["code"]) == (502, "payment_gateway_unavailable")
        assert shop.payment(pg_order_id).status.value == "pending"

    def test_a_retry_after_the_cart_changed_gets_a_new_price_from_paypal(self, shop, paypal):
        # The same key as an attempt PayPal saw but we lost: its order has the old amount.
        key = uuid.uuid4()
        shop.fill_cart(units=1)
        paypal.while_waiting = lambda: (_ for _ in ()).throw(RuntimeError("our side crashed"))
        assert shop.try_order(units=1, key=key).status_code == 500
        paypal.while_waiting = None
        paypal._created_by_request[paypal.creates[0]] = "PAYPAL-OLD"
        paypal.orders["PAYPAL-OLD"] = {"status": "CREATED", "amount": "1100", "capture": None}

        shop.fill_cart(units=1)
        pg_order_id = shop._started(shop.try_order(units=2, key=key), approve=True)
        assert paypal.orders[pg_order_id]["amount"] == "2200"

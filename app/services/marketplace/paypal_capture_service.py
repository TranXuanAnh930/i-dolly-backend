import logging
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum

import httpx
from sqlalchemy import func
from sqlalchemy.orm import Query, Session

from app.db.models.marketplace import Payment
from app.exception.checkout import PaymentGatewayError, PaymentInProgressError, PaymentNotApprovedError
from app.exception.db_triggers import commit_or_raise
from app.schema.marketplace import PaymentStatus
from app.services.events.lottery_expiry_service import LotteryExpiryService
from app.services.marketplace.payment_goods import PaymentGoods
from app.services.marketplace.payment_service import PaymentService
from app.utils.paypal_client import (
    capture_id_from_response,
    capture_order,
    capture_status_from_response,
    get_order,
    issue_from_error,
)

logger = logging.getLogger(__name__)

# The job leaves a capture alone this long: the request that started it may still be running.
_ANSWER_EXPECTED_WITHIN = timedelta(minutes=2)
# A payment PayPal never captured is given up after this long, instead of charging the fan late.
_GIVE_UP_AFTER = timedelta(hours=1)
# The worker runs one task at a time and each payment can take two slow calls.
_BATCH_SIZE = 10

# PayPal's error codes (`details[0].issue`) that say for certain that no money moved.
_DECLINED_ISSUES = {"INSTRUMENT_DECLINED", "TRANSACTION_REFUSED", "PAYER_CANNOT_PAY"}
_NOT_APPROVED_ISSUES = {"ORDER_NOT_APPROVED", "PAYER_ACTION_REQUIRED"}
_ALREADY_CAPTURED_ISSUE = "ORDER_ALREADY_CAPTURED"


class PaypalOutcome(str, Enum):
    paid = "paid"
    failed = "failed"              # definite: no money was taken, or it was given back
    not_approved = "not_approved"  # definite: no money was taken, and the fan can still approve
    not_captured = "not_captured"  # a lookup only: nobody has asked PayPal for the money yet
    held = "held"                  # PayPal has the capture but is still deciding
    unknown = "unknown"            # no usable answer: the money may or may not have moved


@dataclass(frozen=True)
class PaypalAnswer:
    outcome: PaypalOutcome
    capture_id: str | None = None


@dataclass(frozen=True)
class Claim:
    """`payment_id` is set only when the caller may now ask PayPal for the money. Otherwise
    `payment` is the answer as it stands (None: nothing of theirs to capture)."""
    payment: Payment | None = None
    payment_id: uuid.UUID | None = None


class PaypalCaptureService:
    """Takes the money for an approved PayPal payment: claim -> ask PayPal -> settle.

    Two rules. No transaction is open while PayPal is being asked, so a slow answer holds no row
    lock and no pooled connection. And a payment ends only on a definite answer: until then it stays
    `pending` with its seat or stock reserved, and reconcile() finds out what happened.
    """

    # --- 1. claim

    @staticmethod
    def _claim(db: Session, pg_order_id: str, user_id: uuid.UUID | None) -> Claim:
        """Reserve the goods and mark the payment as being captured, in one short transaction."""
        payment = db.query(Payment).filter(Payment.pg_order_id == pg_order_id).with_for_update().populate_existing().first()
        if payment is None or payment.status != PaymentStatus.pending or (user_id and payment.user_id != user_id):
            return Claim()
        if payment.capture_in_progress:
            return Claim(payment=payment)
        goods = PaymentGoods.lock(db, payment)
        if goods is None or not goods.is_unpaid:
            return Claim()
        if PaypalCaptureService._other_capture_in_progress(db, payment):
            raise PaymentInProgressError("Another capture is in progress for this ticket")
        if goods.is_overdue_win:
            LotteryExpiryService.expire_win(goods.ticket, goods.ticket_type)
            payment.status = PaymentStatus.cancelled
            commit_or_raise(db)
            goods.clear_caches()
            return Claim()
        if not goods.is_available:
            return Claim(payment=PaymentService.fail_uncapturable_payment(db, payment))
        goods.reserve()
        payment_id = payment.id  # reading it after the commit would open a new transaction
        payment.capture_started_at = datetime.now(timezone.utc)
        commit_or_raise(db)
        goods.clear_caches()
        return Claim(payment_id=payment_id)

    @staticmethod
    def _other_capture_in_progress(db: Session, payment: Payment) -> bool:
        """A lottery win can have several PayPal payments; only one may be captured. Call with the
        ticket locked, so none can start meanwhile."""
        return payment.ticket_id is not None and db.query(Payment.id).filter(
            Payment.ticket_id == payment.ticket_id, Payment.id != payment.id,
            Payment.status == PaymentStatus.pending, Payment.capture_started_at.is_not(None),
        ).first() is not None

    # --- 2. ask PayPal (no database here)

    @staticmethod
    def _read_order(order: dict) -> PaypalAnswer:
        """What an order says about the money. It moved only if the capture itself is COMPLETED: a
        COMPLETED order can carry a PENDING or a DECLINED capture."""
        capture_id, status = capture_id_from_response(order), capture_status_from_response(order)
        if status == "COMPLETED":
            return PaypalAnswer(PaypalOutcome.paid, capture_id)
        if status == "PENDING":
            return PaypalAnswer(PaypalOutcome.held, capture_id)
        if status in ("DECLINED", "FAILED", "REFUNDED"):
            return PaypalAnswer(PaypalOutcome.failed)
        if status is None and order.get("status") in ("CREATED", "SAVED", "APPROVED", "PAYER_ACTION_REQUIRED"):
            return PaypalAnswer(PaypalOutcome.not_captured)
        if status is None and order.get("status") in ("VOIDED", "DECLINED"):
            return PaypalAnswer(PaypalOutcome.failed)
        return PaypalAnswer(PaypalOutcome.unknown, capture_id)

    @staticmethod
    def _look_up(pg_order_id: str) -> PaypalAnswer:
        """Ask PayPal what happened to an order. Raises PaymentGatewayError when PayPal can't be
        asked at all (down, or our credentials are refused)."""
        try:
            return PaypalCaptureService._read_order(get_order(pg_order_id))
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 404:
                # Not proof that nothing was charged: another app's credentials get a 404 too.
                logger.error("PayPal doesn't know order %s; its payment stays pending", pg_order_id)
                return PaypalAnswer(PaypalOutcome.unknown)
            raise PaymentGatewayError("PayPal refused an order lookup") from e
        except httpx.HTTPError as e:
            raise PaymentGatewayError("PayPal couldn't be reached for an order lookup") from e

    @staticmethod
    def _ask_for_money(pg_order_id: str, payment_id: uuid.UUID) -> PaypalAnswer:
        """Capture the order and turn whatever happens, including every error, into an answer."""
        try:
            order = capture_order(pg_order_id, request_id=str(payment_id))
            return PaypalCaptureService._read_order(order)
        except httpx.HTTPError as e:
            issue = issue_from_error(e)
            if issue in _DECLINED_ISSUES:
                return PaypalAnswer(PaypalOutcome.failed)
            if issue in _NOT_APPROVED_ISSUES:
                return PaypalAnswer(PaypalOutcome.not_approved)
            if issue == _ALREADY_CAPTURED_ISSUE:
                try:
                    return PaypalCaptureService._look_up(pg_order_id)
                except PaymentGatewayError:
                    return PaypalAnswer(PaypalOutcome.unknown)
            logger.warning("No definite answer from PayPal for order %s: %s", pg_order_id, issue or repr(e))
            return PaypalAnswer(PaypalOutcome.unknown)

    # --- 3. settle

    @staticmethod
    def _settle(db: Session, payment_id: uuid.UUID, answer: PaypalAnswer) -> Payment | None:
        """Apply PayPal's answer to a claimed payment, in one short transaction. Whoever gets here
        first wins; for anyone later the payment is no longer pending and nothing changes."""
        payment = db.query(Payment).filter(Payment.id == payment_id).with_for_update().populate_existing().first()
        if not payment or not payment.capture_in_progress:
            if answer.outcome == PaypalOutcome.paid and (not payment or payment.status != PaymentStatus.success):
                logger.error("PayPal took the money for payment %s, which has already ended: refund capture %s",
                             payment_id, answer.capture_id)
            return payment
        goods = PaymentGoods.lock(db, payment)

        if answer.capture_id:
            payment.pg_payment_id = answer.capture_id
        if answer.outcome == PaypalOutcome.paid:
            payment.status = PaymentStatus.success
            payment.is_paid = True
            goods.deliver(db, payment)
        elif answer.outcome == PaypalOutcome.failed:
            goods.release()
            PaymentService.cancel_pending_paypal_payment(db, payment, PaymentStatus.failed)
        elif answer.outcome == PaypalOutcome.not_approved:
            goods.release()
            payment.capture_started_at = None
        elif answer.outcome == PaypalOutcome.held:
            goods.remove_from_cart(db)
        # Anything else is not an answer: the payment stays claimed for reconcile().
        commit_or_raise(db)
        goods.clear_caches()
        return payment

    # --- the three steps together

    @staticmethod
    def finalize(db: Session, pg_order_id: str, user_id: uuid.UUID | None = None) -> Payment | None:
        """Take the money for an approved payment. Returns it as it now stands: `success`, `failed`,
        or `pending` when PayPal hasn't given a definite answer. None when there is nothing to
        capture, or it isn't `user_id`'s. Raises PaymentNotApprovedError if the fan hasn't approved."""
        claim = PaypalCaptureService._claim(db, pg_order_id, user_id)
        if claim.payment_id is None:
            return claim.payment
        answer = PaypalCaptureService._ask_for_money(pg_order_id, claim.payment_id)
        payment = PaypalCaptureService._settle(db, claim.payment_id, answer)
        if payment and payment.status == PaymentStatus.pending and answer.outcome == PaypalOutcome.not_approved:
            raise PaymentNotApprovedError("This PayPal payment has not been approved yet")
        return payment

    @staticmethod
    def reconcile(db: Session, pg_order_id: str, now: datetime | None = None) -> Payment | None:
        """Find out what happened to a capture that has no answer yet, and settle it. Called by the
        webhook and by the scheduled job. Raises PaymentGatewayError when PayPal can't be asked."""
        now = now or datetime.now(timezone.utc)
        payment = db.query(Payment).filter(Payment.pg_order_id == pg_order_id).first()
        if not payment or payment.status != PaymentStatus.pending:
            return payment
        if payment.capture_started_at is None:
            return PaypalCaptureService.finalize(db, pg_order_id)
        payment_id, started_at = payment.id, payment.capture_started_at
        db.rollback()  # only read so far; no transaction may be open while PayPal is being asked
        answer = PaypalCaptureService._look_up(pg_order_id)
        if answer.outcome == PaypalOutcome.not_captured:
            if started_at <= now - _GIVE_UP_AFTER:
                logger.warning("PayPal never captured order %s in time; its payment is given up", pg_order_id)
                answer = PaypalAnswer(PaypalOutcome.failed)
            else:
                answer = PaypalCaptureService._ask_for_money(pg_order_id, payment_id)
        return PaypalCaptureService._settle(db, payment_id, answer)

    @staticmethod
    def _waiting(db: Session) -> Query:
        return db.query(Payment.pg_order_id).filter(
            Payment.status == PaymentStatus.pending, Payment.capture_started_at.is_not(None))

    @staticmethod
    def count_waiting(db: Session) -> int:
        return PaypalCaptureService._waiting(db).count()

    @staticmethod
    def reconcile_waiting(db: Session, now: datetime | None = None) -> int:
        """The scheduled job: reconcile captures that should have had an answer by now. Returns how
        many were settled. Stops at the first sign that PayPal is down; the next run carries on."""
        now = now or datetime.now(timezone.utc)
        # In random order, so a few that PayPal holds for days can't keep the others waiting.
        waiting = [
            row[0] for row in PaypalCaptureService._waiting(db)
            .filter(Payment.capture_started_at < now - _ANSWER_EXPECTED_WITHIN)
            .order_by(func.random()).limit(_BATCH_SIZE).all()
        ]
        db.rollback()
        settled = 0
        for pg_order_id in waiting:
            try:
                payment = PaypalCaptureService.reconcile(db, pg_order_id, now)
                settled += payment is not None and payment.status != PaymentStatus.pending
            except PaymentGatewayError as e:
                logger.warning("PayPal reconcile stopped early: %s", e)
                break
            except Exception:
                logger.exception("PayPal reconcile failed for order %s", pg_order_id)
            finally:
                db.rollback()
        if settled:
            logger.info("PayPal reconcile: settled %d of %d payments", settled, len(waiting))
        return settled

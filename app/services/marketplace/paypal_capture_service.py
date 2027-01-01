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
        # YOUR CODE 1 (claim)
        raise NotImplementedError("1: claim")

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
        # YOUR CODE 2 (ask)
        raise NotImplementedError("2: ask")

    # --- 3. settle

    @staticmethod
    def _settle(db: Session, payment_id: uuid.UUID, answer: PaypalAnswer) -> Payment | None:
        """Apply PayPal's answer to a claimed payment, in one short transaction. Whoever gets here
        first wins; for anyone later the payment is no longer pending and nothing changes."""
        # YOUR CODE 3 (settle)
        raise NotImplementedError("3: settle")

    # --- the three steps together

    @staticmethod
    def finalize(db: Session, pg_order_id: str, user_id: uuid.UUID | None = None) -> Payment | None:
        """Take the money for an approved payment. Returns it as it now stands: `success`, `failed`,
        or `pending` when PayPal hasn't given a definite answer. None when there is nothing to
        capture, or it isn't `user_id`'s. Raises PaymentNotApprovedError if the fan hasn't approved."""
        # YOUR CODE 4 (the three steps together)
        raise NotImplementedError("4: finalize")

    # --- finding out later

    @staticmethod
    def reconcile(db: Session, pg_order_id: str, now: datetime | None = None) -> Payment | None:
        """Find out what happened to a capture that has no answer yet, and settle it. Called by the
        webhook and by the scheduled job. Raises PaymentGatewayError when PayPal can't be asked."""
        # YOUR CODE 5 (reconcile)
        raise NotImplementedError("5: reconcile")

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

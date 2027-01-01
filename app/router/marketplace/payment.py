import json
import logging
import uuid

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.cache.rate_limit import rate_limit, user_key
from app.db.models.identity import Users
from app.db.models.marketplace import Payment
from app.deps.auth import get_current_user
from app.deps.db import get_db
from app.exception.checkout import PaymentGatewayError
from app.exception.common import ConflictError
from app.exception.handlers import ApiHTTPException
from app.schema.common import MessageResponse
from app.schema.marketplace import PaymentResponse
from app.services.marketplace.payment_service import PaymentService
from app.services.marketplace.paypal_capture_service import PaypalCaptureService
from app.utils.paypal_client import order_id_from_webhook, verify_webhook_signature

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/payment", tags=["Payment"])

async def _raw_body(request: Request) -> bytes:
    # Reads the body asynchronously so the webhook handler itself can be a sync `def`.
    return await request.body()

# Not used by the frontend.
@router.get("/status/all", response_model=list[PaymentResponse])
def check_payment_status_all(user:Users=Depends(get_current_user), _:None=Depends(rate_limit(20,60,user_key)), db:Session=Depends(get_db)) -> list[Payment]:
    return PaymentService.fetch_all_payments(db, user.id)

# Separate lookups for order payments and ticket payments.
@router.get("/status/order/{order_id}", response_model=PaymentResponse)
def check_payment_status(order_id:uuid.UUID, user:Users=Depends(get_current_user), _:None=Depends(rate_limit(20,60,user_key)), db:Session=Depends(get_db)) -> Payment:
    payment = PaymentService.fetch_payment_status(db, user.id, order_id)
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found!")
    return payment

@router.get("/status/ticket/{ticket_id}", response_model=PaymentResponse)
def check_ticket_payment_status(ticket_id:uuid.UUID, user:Users=Depends(get_current_user), _:None=Depends(rate_limit(20,60,user_key)), db:Session=Depends(get_db)) -> Payment:
    payment = PaymentService.fetch_ticket_payment_status(db, user.id, ticket_id)
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found!")
    return payment

# --- PayPal: the capture endpoint, the webhook and the worker's reconcile job all go through
# PaypalCaptureService; whichever gets PayPal's answer first settles the payment.

# Called by the fan's browser after approving on PayPal; verifies the payment belongs to the caller.
# Answers `pending` while PayPal hasn't given a definite answer.
@router.post("/paypal/capture/{pg_order_id}", response_model=PaymentResponse)
def capture_paypal_payment(pg_order_id: str, user: Users = Depends(get_current_user), _: None = Depends(rate_limit(5, 60, user_key)), db: Session = Depends(get_db)) -> Payment:
    try:
        payment = PaypalCaptureService.finalize(db, pg_order_id, user_id=user.id)
    except ConflictError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found, already resolved, or not yours")
    return payment

# Called by the frontend's PayPal cancel page when the fan backs out on PayPal (PayPal appends
# ?token=<PayPal order id> to the cancel URL). Verifies the payment belongs to the caller.
@router.post("/paypal/cancel/{pg_order_id}", response_model=PaymentResponse)
def cancel_paypal_payment(pg_order_id: str, user: Users = Depends(get_current_user), _: None = Depends(rate_limit(5, 60, user_key)), db: Session = Depends(get_db)) -> Payment:
    try:
        payment = PaymentService.cancel_paypal_payment(db, pg_order_id, user.id)
    except ConflictError as e:
        raise HTTPException(status_code=e.status_code, detail=str(e)) from e
    if payment is None:
        raise HTTPException(status_code=404, detail="Payment not found, already resolved, or not yours")
    return payment

# Called by PayPal. No user auth; trust comes from the signature check.
@router.post("/paypal/webhook", response_model=MessageResponse)
def paypal_webhook(request: Request, raw_body: bytes = Depends(_raw_body), db: Session = Depends(get_db)) -> MessageResponse:
    try:
        genuine = verify_webhook_signature(request.headers, raw_body)
    except httpx.HTTPError as e:
        raise PaymentGatewayError("PayPal couldn't verify a webhook signature") from e
    if not genuine:
        raise ApiHTTPException(status_code=400, detail="Webhook signature verification failed", code="invalid_webhook_signature")

    event = json.loads(raw_body)
    pg_order_id = order_id_from_webhook(event)
    event_type = str(event.get("event_type", "")) if isinstance(event, dict) else ""
    # Events can arrive late, twice or out of order, so one about a capture only triggers a lookup.
    # Events that don't refer to an order, or aren't about approving or capturing one, are ignored.
    try:
        if pg_order_id and event_type == "CHECKOUT.ORDER.APPROVED":
            PaypalCaptureService.finalize(db, pg_order_id)
        elif pg_order_id and event_type.startswith("PAYMENT.CAPTURE."):
            PaypalCaptureService.reconcile(db, pg_order_id)
    except ConflictError as e:
        # Nothing was charged for this order, and sending the event again wouldn't change that.
        logger.info("PayPal webhook %s for order %s ignored: %s", event_type, pg_order_id, e)

    # 200 even if nothing was left to do. Anything else makes PayPal send the event again, which is
    # what a PayPal outage needs (PaymentGatewayError, 502).
    return MessageResponse(msg="ok")
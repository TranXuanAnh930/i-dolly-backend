"""Synchronous PayPal REST client: Orders v2 create/capture and webhook signature verification.

No retries or custom exceptions: non-2xx responses raise httpx.HTTPStatusError to the caller.
"""
import json
import time

import httpx

from app.config.settings import settings

_BASE_URLS = {
    "sandbox": "https://api-m.sandbox.paypal.com",
    "live": "https://api-m.paypal.com",
}


def _base_url() -> str:
    return _BASE_URLS[settings.PAYPAL_MODE or "sandbox"]


# Per-process OAuth token cache.
_cached_token: dict = {"access_token": None, "expires_at": 0.0}


def get_access_token() -> str:
    """Client-credentials OAuth token, cached until 60s before it expires."""
    if _cached_token["access_token"] and time.monotonic() < _cached_token["expires_at"]:
        return _cached_token["access_token"]

    response = httpx.post(
        f"{_base_url()}/v1/oauth2/token",
        auth=(settings.PAYPAL_CLIENT_ID, settings.PAYPAL_CLIENT_SECRET),
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data={"grant_type": "client_credentials"},
        timeout=10.0,
    )
    response.raise_for_status()
    data = response.json()

    _cached_token["access_token"] = data["access_token"]
    _cached_token["expires_at"] = time.monotonic() + data["expires_in"] - 60
    return _cached_token["access_token"]


def _auth_headers() -> dict:
    return {
        "Authorization": f"Bearer {get_access_token()}",
        "Content-Type": "application/json",
    }


def _request_id(request_id: str | None) -> dict:
    # PayPal answers a repeated request id with the first result instead of acting again.
    return {"PayPal-Request-Id": request_id} if request_id else {}


def create_order(amount: str, currency: str = "JPY", request_id: str | None = None) -> dict:
    """Create a PayPal order (not yet approved or captured).

    `amount` is a string such as "1100", already tax-inclusive."""
    response = httpx.post(
        f"{_base_url()}/v2/checkout/orders",
        headers={**_auth_headers(), **_request_id(request_id)},
        json={
            "intent": "CAPTURE",
            "purchase_units": [
                {"amount": {"currency_code": currency, "value": amount}}
            ],
            # return/cancel URLs point at the frontend, which calls
            # POST /payment/paypal/capture/{pg_order_id} after the buyer approves.
            "payment_source": {
                "paypal": {
                    "experience_context": {
                        "return_url": f"{settings.FRONTEND_BASE_URL}/payment/paypal/return",
                        "cancel_url": f"{settings.FRONTEND_BASE_URL}/payment/paypal/cancel",
                        "user_action": "PAY_NOW",
                    }
                }
            },
        },
        timeout=10.0,
    )
    response.raise_for_status()
    return response.json()


def extract_approval_url(order_response: dict) -> str | None:
    """Return the buyer approval link ("payer-action", or legacy "approve"), or None."""
    for link in order_response.get("links", []):
        if link.get("rel") in ("payer-action", "approve"):
            return link.get("href")
    return None


def _first_capture(capture_response: dict) -> dict | None:
    for unit in capture_response.get("purchase_units") or []:
        for capture in ((unit or {}).get("payments") or {}).get("captures") or []:
            if isinstance(capture, dict):
                return capture
    return None


def capture_status_from_response(capture_response: dict) -> str | None:
    """The capture's own status (purchase_units[0].payments.captures[0].status), or None.

    It can differ from the order's top-level status: a COMPLETED order can carry a PENDING capture
    (held for review, money not yet moved) or a DECLINED one.
    """
    capture = _first_capture(capture_response)
    return capture.get("status") if capture else None


def capture_id_from_response(capture_response: dict) -> str | None:
    """Capture id from a capture-order response (purchase_units[0].payments.captures[0].id), or None.

    This is the id PayPal refunds are issued against.
    """
    for unit in capture_response.get("purchase_units") or []:
        for capture in ((unit or {}).get("payments") or {}).get("captures") or []:
            if isinstance(capture, dict) and capture.get("id"):
                return capture["id"]
    return None


def order_id_from_webhook(event: dict) -> str | None:
    """PayPal order id a webhook event refers to, or None for events that don't carry one.

    CHECKOUT.ORDER.* events carry the order itself as `resource`; PAYMENT.CAPTURE.* events carry
    the capture, with the order id under supplementary_data.related_ids.
    """
    resource = event.get("resource") if isinstance(event, dict) else None
    if not isinstance(resource, dict):
        return None
    if str(event.get("event_type", "")).startswith("CHECKOUT.ORDER."):
        return resource.get("id")
    related = (resource.get("supplementary_data") or {}).get("related_ids") or {}
    return related.get("order_id")


def issue_from_error(error: httpx.HTTPError) -> str | None:
    """PayPal's own error code for a refused request (`details[0].issue`, e.g. INSTRUMENT_DECLINED),
    or None when PayPal sent none: a timeout, a network failure, a 5xx page."""
    if not isinstance(error, httpx.HTTPStatusError):
        return None
    try:
        details = error.response.json().get("details") or []
        return details[0].get("issue") if details else None
    except (ValueError, AttributeError, TypeError):
        return None


def get_order(paypal_order_id: str) -> dict:
    """The order as PayPal has it now, with its captures once it has been captured."""
    response = httpx.get(
        f"{_base_url()}/v2/checkout/orders/{paypal_order_id}", headers=_auth_headers(), timeout=10.0
    )
    response.raise_for_status()
    return response.json()


def capture_order(paypal_order_id: str, request_id: str | None = None) -> dict:
    """Capture an approved order. Raises httpx.HTTPStatusError (e.g. 422) if not approved yet.

    Asks for the full representation: the default minimal response has no captures, so neither the
    capture's status nor its id (needed for refunds) could be read."""
    response = httpx.post(
        f"{_base_url()}/v2/checkout/orders/{paypal_order_id}/capture",
        headers={**_auth_headers(), **_request_id(request_id), "Prefer": "return=representation"},
        timeout=10.0,
    )
    response.raise_for_status()
    return response.json()


def verify_webhook_signature(headers: dict, body: bytes | str | dict) -> bool:
    """Ask PayPal's verify-webhook-signature endpoint whether this webhook is genuine.

    Headers are matched case-insensitively; `body` may be raw or already parsed. Returns True only
    for a "SUCCESS" verification; missing headers or an unparseable body return False.
    """
    lower_headers = {k.lower(): v for k, v in headers.items()}

    required = ("paypal-transmission-id", "paypal-transmission-time", "paypal-cert-url", "paypal-auth-algo", "paypal-transmission-sig")
    if not all(h in lower_headers for h in required):
        return False

    # Parse the body only after the headers look like a PayPal webhook; a bad body returns False
    # instead of a 500, since anyone can call this endpoint.
    try:
        webhook_event = body if isinstance(body, dict) else json.loads(body)
    except (json.JSONDecodeError, TypeError):
        return False

    response = httpx.post(
        f"{_base_url()}/v1/notifications/verify-webhook-signature",
        headers=_auth_headers(),
        json={
            "transmission_id": lower_headers["paypal-transmission-id"],
            "transmission_time": lower_headers["paypal-transmission-time"],
            "cert_url": lower_headers["paypal-cert-url"],
            "auth_algo": lower_headers["paypal-auth-algo"],
            "transmission_sig": lower_headers["paypal-transmission-sig"],
            "webhook_id": settings.PAYPAL_WEBHOOK_ID,
            "webhook_event": webhook_event,
        },
        timeout=10.0,
    )
    response.raise_for_status()
    return response.json().get("verification_status") == "SUCCESS"

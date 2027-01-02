import json
from unittest.mock import patch

import httpx
import pytest

from app.utils import paypal_client
from app.utils.paypal_client import (
    capture_order,
    create_order,
    extract_approval_url,
    get_access_token,
    get_order,
    issue_from_error,
    verify_webhook_signature,
)

# ───────────────────────────────────────────────────────────────
# The PayPal REST client's own HTTP logic, with httpx.post replaced: the OAuth token cache, the
# order body, the error paths, and webhook signature verification (the only thing that decides
# whether a webhook is trusted). Nothing here reaches PayPal.
# ───────────────────────────────────────────────────────────────

POST = "app.utils.paypal_client.httpx.post"
WEBHOOK_HEADERS = {
    "PayPal-Transmission-Id": "tid", "PayPal-Transmission-Time": "2026-12-08T00:00:00Z",
    "PayPal-Cert-Url": "https://api.paypal.com/cert", "PayPal-Auth-Algo": "SHA256withRSA",
    "PayPal-Transmission-Sig": "sig",
}


def response(status=200, body=None, url="https://api-m.sandbox.paypal.com/x"):
    return httpx.Response(status, json=body if body is not None else {}, request=httpx.Request("POST", url))


@pytest.fixture(autouse=True)
def fresh_token_cache(monkeypatch):
    monkeypatch.setitem(paypal_client._cached_token, "access_token", None)
    monkeypatch.setitem(paypal_client._cached_token, "expires_at", 0.0)
    monkeypatch.setattr(paypal_client.settings, "PAYPAL_MODE", "sandbox")
    monkeypatch.setattr(paypal_client.settings, "PAYPAL_WEBHOOK_ID", "WH-1")


# ─── get_access_token ──────────────────────────────────────────

def test_the_token_is_fetched_once_and_reused():
    with patch(POST, return_value=response(body={"access_token": "tok-1", "expires_in": 3600})) as post:
        assert get_access_token() == "tok-1"
        assert get_access_token() == "tok-1"
    assert post.call_count == 1
    assert post.call_args.args[0] == "https://api-m.sandbox.paypal.com/v1/oauth2/token"
    assert post.call_args.kwargs["data"] == {"grant_type": "client_credentials"}


def test_the_token_is_refetched_once_it_is_within_a_minute_of_expiring():
    with patch(POST, side_effect=[response(body={"access_token": "old", "expires_in": 30}),
                                  response(body={"access_token": "new", "expires_in": 3600})]) as post:
        assert get_access_token() == "old"   # expires_in 30 < the 60 s margin: already stale
        assert get_access_token() == "new"
    assert post.call_count == 2


def test_live_mode_uses_the_live_host(monkeypatch):
    monkeypatch.setattr(paypal_client.settings, "PAYPAL_MODE", "live")
    with patch(POST, return_value=response(body={"access_token": "t", "expires_in": 3600})) as post:
        get_access_token()
    assert post.call_args.args[0].startswith("https://api-m.paypal.com/")


def test_a_rejected_token_request_raises():
    with patch(POST, return_value=response(401, {"error": "invalid_client"})):
        with pytest.raises(httpx.HTTPStatusError):
            get_access_token()
    assert paypal_client._cached_token["access_token"] is None


# ─── create_order / capture_order ──────────────────────────────

def test_create_order_sends_the_amount_and_the_frontend_return_urls(monkeypatch):
    monkeypatch.setattr(paypal_client.settings, "FRONTEND_BASE_URL", "https://shop.example")
    with patch("app.utils.paypal_client.get_access_token", return_value="tok"), \
         patch(POST, return_value=response(201, {"id": "ORDER-1"})) as post:
        assert create_order("1100") == {"id": "ORDER-1"}

    body = post.call_args.kwargs["json"]
    assert body["intent"] == "CAPTURE"
    assert body["purchase_units"] == [{"amount": {"currency_code": "JPY", "value": "1100"}}]
    context = body["payment_source"]["paypal"]["experience_context"]
    assert context["return_url"] == "https://shop.example/payment/paypal/return"
    assert context["cancel_url"] == "https://shop.example/payment/paypal/cancel"
    assert post.call_args.kwargs["headers"]["Authorization"] == "Bearer tok"


@pytest.mark.parametrize("call", [lambda: create_order("1100"), lambda: capture_order("ORDER-1")])
def test_order_calls_raise_on_an_error_response(call):
    with patch("app.utils.paypal_client.get_access_token", return_value="tok"), \
         patch(POST, return_value=response(422, {"name": "UNPROCESSABLE_ENTITY"})):
        with pytest.raises(httpx.HTTPStatusError):
            call()


def test_extract_approval_url():
    links = [{"rel": "self", "href": "s"}, {"rel": "payer-action", "href": "https://paypal/approve"}]
    assert extract_approval_url({"links": links}) == "https://paypal/approve"
    assert extract_approval_url({"links": [{"rel": "approve", "href": "legacy"}]}) == "legacy"
    assert extract_approval_url({"links": [{"rel": "self", "href": "s"}]}) is None
    assert extract_approval_url({}) is None


def test_a_request_id_is_sent_so_a_repeat_does_nothing_twice():
    with patch("app.utils.paypal_client.get_access_token", return_value="tok"), \
         patch(POST, return_value=response(201, {"id": "ORDER-1"})) as post:
        create_order("1100", request_id="create-1")
        capture_order("ORDER-1", request_id="capture-1")
        capture_order("ORDER-1")
    sent = [call.kwargs["headers"].get("PayPal-Request-Id") for call in post.call_args_list]
    assert sent == ["create-1", "capture-1", None]


def test_get_order_reads_the_order():
    with patch("app.utils.paypal_client.get_access_token", return_value="tok"), \
         patch("app.utils.paypal_client.httpx.get", return_value=response(body={"id": "ORDER-1", "status": "APPROVED"})) as get:
        assert get_order("ORDER-1")["status"] == "APPROVED"
    assert get.call_args.args[0].endswith("/v2/checkout/orders/ORDER-1")


@pytest.mark.parametrize("status, body, issue", [
    (422, {"details": [{"issue": "INSTRUMENT_DECLINED"}]}, "INSTRUMENT_DECLINED"),
    (422, {"name": "UNPROCESSABLE_ENTITY"}, None),
    (422, {"details": []}, None),
    (500, ["not", "an", "object"], None),
])
def test_issue_from_error_is_paypals_own_code(status, body, issue):
    answer = response(status, body)
    assert issue_from_error(httpx.HTTPStatusError("refused", request=answer.request, response=answer)) == issue


def test_issue_from_error_without_an_answer():
    page = httpx.Response(502, text="<html>", request=httpx.Request("POST", "https://x"))
    assert issue_from_error(httpx.HTTPStatusError("bad gateway", request=page.request, response=page)) is None
    assert issue_from_error(httpx.ReadTimeout("no answer")) is None


# ─── verify_webhook_signature ──────────────────────────────────

EVENT = {"id": "WH-EVT-1", "event_type": "PAYMENT.CAPTURE.COMPLETED", "resource": {}}


@pytest.mark.parametrize("verdict, expected", [("SUCCESS", True), ("FAILURE", False)])
def test_paypal_decides_whether_the_webhook_is_genuine(verdict, expected):
    with patch("app.utils.paypal_client.get_access_token", return_value="tok"), \
         patch(POST, return_value=response(body={"verification_status": verdict})) as post:
        assert verify_webhook_signature(WEBHOOK_HEADERS, json.dumps(EVENT)) is expected

    sent = post.call_args.kwargs["json"]
    assert post.call_args.args[0].endswith("/v1/notifications/verify-webhook-signature")
    assert sent["webhook_id"] == "WH-1"
    assert sent["transmission_sig"] == "sig"
    assert sent["webhook_event"] == EVENT


def test_headers_are_matched_case_insensitively():
    lower = {k.lower(): v for k, v in WEBHOOK_HEADERS.items()}
    with patch("app.utils.paypal_client.get_access_token", return_value="tok"), \
         patch(POST, return_value=response(body={"verification_status": "SUCCESS"})):
        assert verify_webhook_signature(lower, EVENT) is True


@pytest.mark.parametrize("missing", list(WEBHOOK_HEADERS))
def test_a_missing_paypal_header_is_rejected_without_calling_paypal(missing):
    headers = {k: v for k, v in WEBHOOK_HEADERS.items() if k != missing}
    with patch(POST) as post:
        assert verify_webhook_signature(headers, json.dumps(EVENT)) is False
    post.assert_not_called()


@pytest.mark.parametrize("body", ["{not json", None])
def test_an_unparseable_body_is_rejected_without_calling_paypal(body):
    with patch(POST) as post:
        assert verify_webhook_signature(WEBHOOK_HEADERS, body) is False
    post.assert_not_called()


def test_a_missing_verification_status_is_not_genuine():
    with patch("app.utils.paypal_client.get_access_token", return_value="tok"), \
         patch(POST, return_value=response(body={})):
        assert verify_webhook_signature(WEBHOOK_HEADERS, EVENT) is False


def test_an_error_from_the_verification_endpoint_raises():
    # Not treated as "genuine": the router answers 5xx and PayPal retries the webhook later.
    with patch("app.utils.paypal_client.get_access_token", return_value="tok"), \
         patch(POST, return_value=response(500, {})):
        with pytest.raises(httpx.HTTPStatusError):
            verify_webhook_signature(WEBHOOK_HEADERS, EVENT)

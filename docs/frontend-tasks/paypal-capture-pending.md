# Frontend task: a PayPal capture can come back pending

English | [日本語](paypal-capture-pending_JP.md)

**Backend change:** `docs/bugs.md` #32 (branch `fix/paypal-capture-status`).
**Type:** not breaking, but without this task a fan can be told a payment failed when it may still
go through.
**Reference:** `docs/api-spec.md` §6, the PayPal flow, step 5. File names are in `i-dolly-frontend`.

## 1. What changed on the backend

`POST /payment/paypal/capture/{pg_order_id}` used to answer `status: "success"` or `"failed"`. It
can now also answer **200 with `status: "pending"`**: PayPal accepted the capture but hasn't
settled it (the capture is `PENDING`, for example held for review). The money may still move. The
ticket or order stays pending; nothing was cancelled.

This is rare, and nothing on the backend settles it automatically yet (`bugs.md` #8).

## 2. What the frontend needs to do

`src/pages/payment/PaypalReturnPage.vue` sets `outcome = payment.status === 'success' ? 'success'
: 'failed'`, so a pending capture is shown as **failed**, which is wrong and could make the fan pay
again.

- Map `status: "pending"` to the existing `'unconfirmed'` outcome (the "We couldn't confirm your
  payment … check History before trying again" state), or to a new "processing" message if you
  prefer wording that doesn't suggest an error. Don't show the failed state.
- Refetch the orders or tickets store for this case too, as for success and failure.

## 3. Acceptance

A mocked capture answering `{ "status": "pending", ... }` shows the unconfirmed (or processing)
state, not "Payment failed", and History is refetched.

# Fix plan: PayPal payments that are charged but never confirmed (bugs.md #8, #30)

English | [日本語](paypal-reconciliation_JP.md)

**Status:** built (`project_status.md` §4 item 85), released in 1.8.0. Run against the real sandbox from a
local stack; a real webhook delivery is still to check.

## Problem

Found by reading the code; step 1 turns each one into a failing test.

1. **A fan can be charged while the order stays `pending` (#8).** `finalize_paypal_payment` calls
   `capture_order`, then commits. If PayPal takes the money but the answer is lost (timeout, restart,
   failed commit), nothing records it. The webhook captures again, PayPal answers
   `ORDER_ALREADY_CAPTURED`, we answer 500, and PayPal retries for three days without ever fixing it.
2. **Waiting for PayPal blocks other fans (#8, #30).** Capture and checkout both call PayPal (10 s
   timeout per request) while holding row locks on the product or ticket type, so everyone else
   buying it waits.
3. **It can take the whole API down.** Each waiting request also holds a database connection, and the
   pool has 10 (`db/session.py`). Ten slow PayPal calls leave none for any other page.
4. **A capture PayPal holds for review is never settled.** The payment stays `pending` (#32).
5. **PayPal's refusals are 500s.** A declined card (`INSTRUMENT_DECLINED`) or an unapproved order
   (`ORDER_NOT_APPROVED`) arrives as an HTTP 422, which nothing handles.

## Design

Two rules: **never call PayPal with a transaction open**, and **never guess about money**: a payment
ends only on a definite answer from PayPal.

### A. Capture in three steps: claim, capture, settle

| Step | Database | What happens |
|---|---|---|
| **Claim** | short transaction | Lock payment → ticket → ticket type (or order → products by id). Run today's checks. **Reserve** the seat or stock. Set `payment.capture_started_at`. Commit |
| **Capture** | none, no connection held | `capture_order` with `PayPal-Request-Id` = the payment id, so a repeat can't charge twice |
| **Settle** | short transaction | Lock the same rows. If the payment is still `pending`, apply the answer once |

Reserving in the claim means we never take money for something already sold out, so no automatic
refund is needed.

| PayPal's answer | Result |
|---|---|
| Capture `COMPLETED` | Paid. Same effects as today (status, cart, notification, analytics), stock already counted |
| `INSTRUMENT_DECLINED`, or a declined or failed capture | `failed`; the seat or stock is given back; the ticket or order is cancelled (a lottery win stays payable until its deadline) |
| `ORDER_NOT_APPROVED`, `PAYER_ACTION_REQUIRED` | The claim is undone, the payment stays `pending`. 409 `payment_not_approved` |
| Capture `PENDING` | Stays claimed and reserved; capture id saved |
| `ORDER_ALREADY_CAPTURED` | Look the order up and settle from that |
| Timeout, 5xx, 401, 429, anything unknown | Stays claimed and reserved. 200 with status `pending`, which the frontend already shows as "processing" |

`payment.status` keeps its four values, so the API contract doesn't change. The one migration adds a
nullable column, `capture_started_at`.

### B. One way to find out what happened

`reconcile(payment)` asks PayPal for the order (`GET /v2/checkout/orders/{id}`) and settles from the
answer. Two callers:

- **The webhook.** An approved order still starts a capture, for a fan who closed the tab. Any event
  about a capture only triggers a lookup. Events can arrive late, twice or out of order; a lookup is
  always current. If PayPal can't be reached we answer 502, so it sends the event again.
- **A Beat job**, every 5 minutes, for payments claimed more than 2 minutes ago. It makes the fix
  independent of the webhook, which has never received a real delivery.

If the lookup shows the order was never captured, the job captures it with the same request id. After
an hour it gives up instead: the payment fails and the goods are released, rather than charging a fan
long after they left. The worker runs one task at a time, so the job takes at most 10 payments per
run and stops at the first network error.

### C. Everything else that ends a pending payment must respect a claim

| Path | While a capture is in progress |
|---|---|
| Fan cancels on PayPal's page | 409 `payment_in_progress` |
| Fan checks out again (cart) | 409 `payment_in_progress` until PayPal answers, or the cart could be paid twice. Once a capture is held for review, its items leave the cart and the fan can shop on |
| Fan checks out again (same concert) | 409 `payment_in_progress` |
| Fan pays a lottery win again | 409 `payment_in_progress` |
| Lottery deadline sweep | Skips the ticket until the payment settles |

### D. Checkout: create the PayPal order before taking locks (#30)

1. Run the existing checks without locks, so a sold-out item still answers "sold out".
2. End the transaction, then call `create_order` with `PayPal-Request-Id` = the idempotency key plus
   the amount. With the key alone, a retry after the cart changed could get the old order back, at
   the old price.
3. Run the checkout as today: lock, check again, insert, commit.

If step 3 refuses, the PayPal order is left unused. That's harmless: nobody has its approval link.

| Option | Verdict |
|---|---|
| **Create first, then lock** | **Chosen.** If PayPal is down, nothing was written, as today |
| Save the order, commit, then call PayPal | Needs clean-up when PayPal fails, and leaves cancelled orders in the fan's history |

### E. Frontend

- Return page: while the status is `pending`, ask again a few times before showing "processing". The
  webhook and the browser can arrive together, and the second one sees a payment in progress.
- Cancel page: on `payment_in_progress`, don't say the checkout was cancelled.
- Messages for the two new codes, in English and Japanese.

### Options not taken

| Option | Why not |
|---|---|
| Keep the locks, shorten the timeout | The charged-but-pending bug stays |
| Trust the webhook's content | Out-of-order events, and nothing works while deliveries fail |
| Capture in a Celery task | The fan waits behind emails and draws, and the lost-answer problem just moves there |
| Capture first, refund if sold out | Charges fans for nothing, and a refund can fail too |

## Steps

One branch per repo (`fix/paypal-reconciliation`), one commit per step.

1. **A fake PayPal and failing tests.** The fake remembers orders, and can lose an answer after
   charging, hang, decline or hold for review. Tests for problems 1–5 must fail on today's code. To
   prove the locks are gone, while the fake "hangs" another connection takes the same row with
   `NOWAIT`, and the pool has no connection checked out.
2. Migration, and the PayPal client: request ids, `get_order`, and errors with PayPal's own code.
3. Claim, capture, settle (A) and the guards (C).
4. Webhook and job (B).
5. Checkout (D).
6. **Crash test:** stop the process after each step of A, run the job, and compare. Then random
   sequences of pay, cancel, retry, webhook and job. Always true at the end: charged if and only if
   confirmed, never charged twice, and sold counts equal to paid plus reserved.
7. Frontend (E) with mocked end-to-end tests.
8. Docs in both languages, and practice exercises (local only).
9. Real sandbox run, then release 1.8.0, backend first.

## Rollout

1. **Before:** count live PayPal payments still `pending`. Expected none that matter: the live site
   uses the sandbox, so no real money is involved. Payments held before this release have no
   reservation and the job ignores them.
2. **Credentials:** valid sandbox keys in Render, on the API **and, new, on the worker**
   (`PAYPAL_CLIENT_ID`, `PAYPAL_CLIENT_SECRET`, `PAYPAL_MODE`). Without them the job can't look
   anything up; it logs an error if a payment is waiting.
3. **Deploy:** the API runs the migration when it starts. Restart the worker after it, because the
   old sweep doesn't know about claims.
4. **Undo:** roll the code back; the extra column is harmless. First let the job finish any claimed
   payment, or its reservation stays.

**To check in the sandbox,** because PayPal's documentation isn't clear about it (results of 2027-01-02):

- where the capture appears in the order lookup: **where the code reads it**, in
  `purchase_units[0].payments.captures`;
- a forced decline, with the `PayPal-Mock-Response` header: **works**, and needs no approval first;
- one real webhook delivery: **not checked yet**, it needs a deployed API.

## Not included

- Refunds, including for a cancelled concert. A refund made in PayPal's dashboard isn't copied back.
- A confirmation email when a PayPal payment completes. There is none today, only the notification.
- Ending PayPal checkouts that were never approved. No money moves, and the fan's next checkout
  already clears them.

## Decisions (2027-01-02): all four as recommended

1. **Reserve the seat or stock when the capture starts?** Recommended. The alternative is to charge
   first and refund.
2. **Give up after one hour** if PayPal was never captured? Recommended. Shorter frees goods sooner;
   longer risks a surprise charge.
3. **Block a second cart checkout** while the first payment is unresolved (normally seconds, minutes
   if PayPal is down)? Recommended, because the alternative is a possible double purchase.
4. **Release as 1.8.0?** Recommended: it adds a migration, a job and two error codes.

## Sources

- [Orders API troubleshooting](https://developer.paypal.com/api/rest/integration/orders-api/troubleshooting):
  look an already captured order up to get its capture.
- [Idempotency](https://developer.paypal.com/api/rest/reference/idempotency/): `PayPal-Request-Id`.
- [Webhooks](https://developer.paypal.com/api/rest/webhooks/): up to 25 retries over 3 days.
- [Webhook event names](https://developer.paypal.com/api/rest/webhooks/event-names/).
- [Negative testing](https://developer.paypal.com/tools/sandbox/negative-testing/request-headers/):
  `PayPal-Mock-Response`.

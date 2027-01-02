# Integration test cases: release 1.8.0

English | [日本語](it-test-cases_JP.md)

Manual integration tests to run on the deployment (Render API and worker, Supabase, the frontend)
for release 1.8.0 (`CHANGELOG.md`, backend and frontend): PayPal payments that settle on PayPal's
own answer (`plans/paypal-reconciliation.md`, `bugs.md` #8, #30). Written 2027-01-02. **All PayPal
cases have passed against the real sandbox, on a local stack or on the deployment (§2). The regression cases
haven't been run.**

The automated suites already prove the logic (`test-coverage.md`, CI, the frontend's mocked
Playwright suite), but against a fake PayPal. These cases check what only the real sandbox shows:
what PayPal really answers, a real webhook delivery, and the job on the real worker.

## 1. Before you start

- **URLs.** `{FRONTEND}` and `{API}` in the steps are the dev frontend and API. The API cases use
  Swagger at `{API}/docs`: copy the account's bearer token from DevTools (the `Authorization`
  header of any API request) and use **Authorize**.
- **Builds.** Backend and frontend from `develop` (or `release/1.8.0`), migration head
  `b7c2e9d4f1a6`. Deploy the backend first, and restart the worker after the API has migrated.
- **PayPal.** `PAYPAL_MODE=sandbox`, and the same sandbox app's `PAYPAL_CLIENT_ID` and
  `PAYPAL_CLIENT_SECRET` on the API **and the worker**. In that app, a webhook to
  `{API}/payment/paypal/webhook` for `CHECKOUT.ORDER.APPROVED` and the `PAYMENT.CAPTURE.*` events, its
  id in the API's `PAYPAL_WEBHOOK_ID`. A sandbox personal account to pay with.
- **PayPal order id.** `{ORDER}` in the steps is the `token=` value in the address of PayPal's page.
- **Access.** Supabase SQL, the logs of the API and the worker, and the API's **Shell** in Render.
  PAY-06 to PAY-08 use a Python session there:

  ```python
  import main  # loads every model
  from app.db.session import session
  from app.services.marketplace.paypal_capture_service import PaypalCaptureService as P
  db = session()
  ```

- **Recording results.** Copy the cases into a sheet with a Result column (Pass, Fail, Blocked)
  and a bug link per case; a failure goes to `bugs.md` with its case id.

| Alias | Email | Company | Role | How you get it |
|---|---|---|---|---|
| ADMIN | `admin@example.com` | — | admin | seeded |
| OWNER-A | `manager.nova@example.com` | Nova Entertainment | owner | seeded |
| EDITOR-A | inbox 1 | Nova Entertainment | editor | made in the 1.6.0 run, or invited by OWNER-A from Team |
| FAN | `alex.fan@example.com` | — | fan | seeded |

Seeded accounts use `SEED_PASSWORD` (`Password123!` by default).

**Run order:** Deployment → PayPal → Regression. A case's **Needs**
names the cases it depends on.

## 2. Summary

| Area | Cases | P1 | What it checks |
|---|---|---|---|
| Deployment and jobs (`DEP-`) | 2 | 2 | The migration ran; the worker runs the PayPal job. |
| PayPal sandbox (`PAY-`) | 8 | 6 | Paying, cancelling, and payments whose answer was lost. |
| Regression (`REG-`) | 15 | 6 | The fan flows and the rest of the app still work. |
| **Total** | **25** | **14** | |

**Local run, 2027-01-02:** Docker on a Mac (API, worker with Beat, Postgres, Redis, frontend) with the real
PayPal sandbox. Afterwards each of the six payments was compared with PayPal's own record: the four paid ones
were charged once, with the same amount and capture id, and the other two not at all.

| Case | Result | What it showed |
|---|---|---|
| DEP-01, DEP-02 | Pass | The migration ran on a new database; the job runs every 5 minutes. |
| PAY-01, PAY-02, PAY-03, PAY-04 | Pass | As expected. In PAY-02 the stock went from 800 to 798. |
| PAY-05 | Not run | PayPal can't reach a local API; run on the deployment below. |
| PAY-06 | Pass | The job took the money and confirmed the order: `settled 1 of 1`. |
| PAY-07 | Pass | Run with a ticket. The lookup shows the capture where the code reads it, and the job confirmed the ticket without charging again. |
| PAY-08 | Pass | PayPal declined with 422 `INSTRUMENT_DECLINED`, without an approval first. |
| REG-01 to REG-15 | Not run | |

In PAY-06 and PAY-07 a script made the claim and kept it fresh until the payment was approved, so the
2-minute limit in the steps didn't matter; no process was really stopped. In PAY-06 the second checkout
(step 4) was sent to the API directly, before the approval.

**Deployment run, 2027-01-02,** after 1.8.0 was deployed (Render API and worker, Supabase, Vercel):

| Case | Result | What it showed |
|---|---|---|
| PAY-01 | Pass | Two tickets paid. PayPal's record of the first showed one charge of the same amount. |
| PAY-05 | Pass | The first real webhook delivery: it confirmed the ticket within a minute. Instead of blocking the request, the fan was logged out of the site before approving, so the page couldn't ask for the money. |
| Worker's PayPal settings | Pass | In the worker's Shell, `get_order` on PAY-01's order answered `COMPLETED`. |

**Still to run on the deployment:** DEP-01 and DEP-02 (read the version and the job's log), a full PAY-06, and the
regression cases.

## 3. Cases

### 3.1 Deployment and jobs

#### DEP-01 · The migration ran

`P1` · Ops · **Account:** — · **Needs:** Database access, the new build on the API and the worker

**Steps**

1. SQL: select version_num from alembic_version;
2. SQL: select count(*) from payment where capture_started_at is not null;

**Expected:** Step 1: `b7c2e9d4f1a6`. Step 2: 0 before the PAY cases.

#### DEP-02 · The worker runs the PayPal job

`P1` · Ops · **Account:** — · **Needs:** DEP-01

**Steps**

1. Wait 5 minutes after the worker starts, then read its log.

**Expected:** `app.tasks.maintenance.reconcile_paypal_payments` is in the list of tasks, and it `succeeded`.
This doesn't prove that the worker's PayPal settings are right: only PAY-06 does.

### 3.2 PayPal sandbox

#### PAY-01 · A ticket bought with PayPal

`P1` · UI · **Account:** FAN · **Needs:** DEP-01, an open direct sale

**Steps**

1. Buy a ticket with PayPal and approve it.
2. Open History, and the sandbox business account's activity.

**Expected:** Step 1: **Payment successful!**. Step 2: the ticket is paid, and PayPal shows one payment
of the same amount.

#### PAY-02 · An order bought with PayPal

`P1` · UI · **Account:** FAN · **Needs:** DEP-01

**Steps**

1. Note the product's stock, buy 2 units with PayPal and approve it.
2. Open History, the cart and the product page.

**Expected:** The order is confirmed, the cart no longer has the product, and its stock is down by exactly 2.

#### PAY-03 · Cancelling on PayPal

`P1` · UI · **Account:** FAN · **Needs:** DEP-01

**Steps**

1. Check out an order with PayPal, and cancel on PayPal's page.

**Expected:** **Payment cancelled**. The order is cancelled, the cart is kept, the stock is unchanged, and
nothing was charged.

#### PAY-04 · Capturing before the fan approves

`P2` · API · **Account:** FAN · **Needs:** DEP-01

**Steps**

1. Check out an order with PayPal and stay on PayPal's page.
2. Swagger: POST /payment/paypal/capture/{ORDER}.
3. Approve on PayPal's page.

**Expected:** Step 2: 409 `payment_not_approved`, and the stock is unchanged. Step 3: the payment
succeeds as in PAY-02.

#### PAY-05 · The fan never comes back from PayPal

`P1` · UI · **Account:** FAN · **Needs:** PAY-01, the webhook

**Steps**

1. In DevTools, block requests to `*/payment/paypal/capture/*`.
2. Buy a ticket with PayPal and approve it.
3. After a minute, open History and the sandbox's list of webhook events.

**Expected:** Step 2: the page says the payment couldn't be confirmed, because the request was blocked. Step 3:
the ticket is paid. PayPal delivered `CHECKOUT.ORDER.APPROVED` and got 200. If the ticket is still
pending, check the API's log for the delivery.

#### PAY-06 · The app stops before asking for the money

`P1` · Ops, UI · **Account:** FAN · **Needs:** DEP-02

**Steps**

1. Check out an order with PayPal. Sign in on PayPal's page, and don't approve yet.
2. API's Shell: `claim = P._claim(db, "{ORDER}", None); claim`, which reserves the goods and asks nobody.
3. Approve on PayPal's page within 2 minutes of step 2.
4. Check out the same cart again with PayPal.
5. Wait up to 7 minutes, then read the worker's log and open History.

**Expected:** Step 2: a `Claim` with a `payment_id`; the stock is down. Step 3: the page waits a few seconds, then
**Your payment is being processed**. Step 4: refused, 409 `payment_in_progress`. Step 5:
`PayPal reconcile: settled 1 of 1 payments`; the order is confirmed and was charged once.

#### PAY-07 · The app stops after the money was taken

`P1` · Ops, UI · **Account:** FAN · **Needs:** PAY-06

**Steps**

1. Do steps 1 to 3 of PAY-06 with a new order.
2. At once, in the same Python session: `P._ask_for_money("{ORDER}", claim.payment_id)`, with `claim` the
   result of step 2. Its answer isn't saved.
3. Wait up to 7 minutes, then open History.

**Expected:** Step 2: `paid`, with a capture id. Step 3: the order is confirmed, settled by the webhook
(usually within seconds) or by the job. PayPal shows one payment. If the order stays pending, the order
lookup doesn't show the capture where the code reads it: that is a bug.

#### PAY-08 · A declined payment

`P2` · Ops, UI · **Account:** FAN · **Needs:** DEP-01

**Steps**

1. Check out an order with PayPal and stay on PayPal's page.
2. API's Shell, so that PayPal's sandbox simulates a decline:

   ```python
   import app.utils.paypal_client as pc
   headers = pc._auth_headers
   pc._auth_headers = lambda: {**headers(), "PayPal-Mock-Response": '{"mock_application_codes": "INSTRUMENT_DECLINED"}'}
   P.finalize(db, "{ORDER}").status
   ```

3. Open History and the product page. Close the Python session.

**Expected:** Step 2: `failed`. Step 3: the order is cancelled, the cart is kept, and the stock is back. The
order doesn't have to be approved first.

### 3.3 Regression

#### REG-01 · Public pages, logged out

`P1` · UI · **Account:** logged out · **Needs:** —

**Steps**

1. Open Events, an event, Members, an idol, Groups, a group, Store, a product, Guidelines, About,
   Contact.

**Expected:** Each loads with data, shows no console links, and logs no errors in the browser
console.

#### REG-02 · Fan registers and logs in

`P1` · UI · **Account:** new fan · **Needs:** —

**Steps**

1. Register with inbox 4.
2. Verify the email if asked.
3. Log in.

**Expected:** Lands on /events with the fan menu.

#### REG-03 · Direct-sale ticket, mock payment approved

`P1` · UI · **Account:** FAN · **Needs:** An event with an open direct-sale campaign

**Steps**

1. Open an event on direct sale; buy a ticket.
2. Payment: Mock › approve.

**Expected:** The ticket is in History as paid; the tier's remaining count drops by one.

#### REG-04 · Direct-sale ticket, mock payment declined

`P1` · UI · **Account:** FAN · **Needs:** As REG-03

**Steps**

1. Buy a ticket with Mock › decline.
2. Buy again with approve.

**Expected:** Step 1: a payment-failed message; no ticket held; the remaining count is unchanged.
Step 2: works.

#### REG-05 · Lottery entry, draw and winner's payment

`P1` · UI · **Account:** FAN, another fan, OWNER-A · **Needs:** An event with an open lottery
campaign

**Steps**

1. Two fans apply with ranked tiers.
2. OWNER-A runs the draw (Console › the event › Draw lottery).
3. The winner pays with Mock.

**Expected:** Each fan sees won or lost, with a notification. The winner's payment issues the
ticket.

#### REG-06 · Merch order, then shipping by the company

`P1` · UI · **Account:** FAN, EDITOR-A · **Needs:** EDITOR-A exists

**Steps**

1. FAN adds a Nova album to the cart and checks out (Mock › approve).
2. EDITOR-A: Orders › Ship on that order.
3. FAN: History.

**Expected:** Step 2: the order is listed with the buyer's name and address; Ship works. Step 3:
shown as shipped.

#### REG-07 · Past and cancelled concerts

`P2` · UI, API · **Account:** FAN · **Needs:** A past and a cancelled concert

**Steps**

1. Open Events.
2. Open a past concert, then a cancelled one.
3. Swagger: POST /tickets/checkout for the past concert's direct-sale tier.

**Expected:** Step 1: upcoming events first, then **Past events**. Step 2: nothing to buy. Step 3: 400
`not_on_sale`.

#### REG-08 · A fan buys a platform product

`P2` · UI · **Account:** FAN, ADMIN, OWNER-A · **Needs:** A platform product (ADMIN: Products › Add product, owner The platform)

**Steps**

1. FAN buys the product from the platform product.
2. ADMIN: Orders, no company picked.
3. OWNER-A: Orders.

**Expected:** Step 1 works. Step 2 lists the order. Step 3 does not.

#### REG-09 · Managers don't see platform products

`P2` · UI · **Account:** OWNER-A · **Needs:** A platform product, REG-08

**Steps**

1. Products and Orders.

**Expected:** No platform product, and no order that holds only platform products.

#### REG-10 · Deactivate and reactivate a product

`P2` · UI · **Account:** EDITOR-A, FAN · **Needs:** —

**Steps**

1. EDITOR-A deactivates a Nova product that FAN bought before.
2. FAN: Store, cart, the product's URL, History.
3. EDITOR-A reactivates it.

**Expected:** Step 2: gone from the Store and the cart; its URL shows not found with a link to the
Store; History keeps its name. Step 3: back in the Store.

#### REG-11 · Password change and reset

`P2` · UI · **Account:** FAN · **Needs:** —

**Steps**

1. Account settings › change the password; reload.
2. Log out › Forgot password; open the reset link, set a password; open the link again.

**Expected:** Step 1: still logged in. Step 2: the link works once; the second time it says expired
or used.

#### REG-12 · Notifications

`P3` · UI · **Account:** FAN, OWNER-A · **Needs:** REG-05, REG-06

**Steps**

1. After REG-05 and REG-06, open the header notifications for each.

**Expected:** The unread count matches; each notification opens the right page.

#### REG-13 · Fan's account settings and fan-only pages

`P2` · UI · **Account:** FAN · **Needs:** —

**Steps**

1. Account settings: add a shipping address; save.
2. Open the More menu; open History, Contact, About.

**Expected:** The address saves and is offered at checkout. History, Contact and About are in the
menu and open.

#### REG-14 · Uploaded images survive a redeploy

`P2` · UI · **Account:** EDITOR-A · **Needs:** STORAGE_BACKEND=s3 on dev

**Steps**

1. Upload an idol photo and a product image.
2. After the next dev redeploy, open them in the console and on the public pages.

**Expected:** The images show before and after the redeploy (S3 storage, not the container's disk).

#### REG-15 · Contact page FAQ answer

`P3` · UI · **Account:** FAN · **Needs:** Claude API key configured on dev

**Steps**

1. Contact: ask a question the FAQ covers.

**Expected:** An instant answer appears; the inquiry form still sends.

## 4. What these cases don't cover

- Refunds for tickets sold before a cancellation: not built.
- Drawing the demo's lotteries: a manager has to do it.
- A capture PayPal holds for review (`PENDING`), and giving a payment up after an hour: only the
  automated tests, with a fake PayPal.
- Refunding money taken for a payment that had already ended: not built. It's logged as an error with
  the capture id.

When this release ships, replace the cases of this page with the next release's, and keep the
setup, the accounts and the regression area.

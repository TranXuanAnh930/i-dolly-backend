# Integration test cases: release 1.7.0 on dev

English | [日本語](it-test-cases_JP.md)

Manual integration tests to run on the dev deployment (Render API and worker, Supabase, the
frontend built from `i-dolly-frontend`'s `develop`) before releasing 1.7.0 (`CHANGELOG.md`,
backend and frontend): whole-yen money (`plans/integer-yen.md`, `bugs.md` #44), and the frontend's
fixes to PayPal tickets, unpaid lottery wins and the guest cart. Written 2026-12-23.

The automated suites already prove the logic (`test-coverage.md`, CI, the frontend's mocked
Playwright suite). These cases check what only a real deployment shows: the migrations against the
data that was on dev before, and the deployed frontend against the deployed API.

## 1. Before you start

- **URLs.** `{FRONTEND}` and `{API}` in the steps are the dev frontend and API. The API cases use
  Swagger at `{API}/docs`: copy the account's bearer token from DevTools (the `Authorization`
  header of any API request) and use **Authorize**.
- **Builds.** Backend and frontend from `develop` (or `release/1.7.0`), migration head
  `9e4a6c1f3d52`. Deploy the backend first.
- **Database access.** DEP-01, DEP-02, DEP-03 and TKT-03 need the Render shell or Supabase SQL.
- **Recording results.** Copy the cases into a sheet with a Result column (Pass, Fail, Blocked)
  and a bug link per case; a failure goes to `bugs.md` with its case id.

| Alias | Email | Company | Role | How you get it |
|---|---|---|---|---|
| ADMIN | `admin@example.com` | — | admin | seeded |
| OWNER-A | `manager.nova@example.com` | Nova Entertainment | owner | seeded |
| EDITOR-A | inbox 1 | Nova Entertainment | editor | made in the 1.6.0 run, or invited by OWNER-A from Team |
| FAN | `alex.fan@example.com` | — | fan | seeded |

Seeded accounts use `SEED_PASSWORD` (`Password123!` by default).

**Run order:** Deployment (DEP-01 before deploying) → Integer yen → Tickets, wins and cart
→ Regression. A case's **Needs**
names the cases it depends on.

## 2. Summary

| Area | Cases | P1 | What it checks |
|---|---|---|---|
| Deployment and data (`DEP-`) | 3 | 3 | The pre-check, the migrations at head, existing orders backfilled. |
| Integer yen (`YEN-`) | 6 | 4 | Whole-yen prices in the forms and API, line totals that add up, integer JSON. |
| Tickets, wins and cart (`TKT-`) | 5 | 2 | PayPal opens for a ticket, unpaid wins stop asking for payment, the guest cart after login. |
| Regression (`REG-`) | 15 | 6 | The fan flows and the rest of the app still work. |
| **Total** | **29** | **15** | |

## 3. Cases

### 3.1 Deployment and data

#### DEP-01 · Pre-check before deploying

`P1` · Ops · **Account:** — · **Needs:** Database access, **before** the new build is deployed

**Steps**

1. Run the pre-check query from `plans/integer-yen.md` (Migrations) in the Supabase SQL editor.

**Expected:** Every count is 0. Any other count: write the rows down, and fix a product with no price
or a price under ¥0.5 before deploying (DEP-02 would fail on it).

#### DEP-02 · Migrations are at head and the columns are integers

`P1` · Ops · **Account:** — · **Needs:** DEP-01, the new build deployed

**Steps**

1. alembic current (Render shell), or select version_num from alembic_version.
2. select table_name, column_name, data_type from information_schema.columns where column_name in
   ('price', 'total_price', 'line_total') and table_schema = 'public' order by 1, 2;

**Expected:** Step 1: 9e4a6c1f3d52. Step 2: every `price` is integer, `cart.total_price`,
`orders.total_price` and `orders_items.line_total` are bigint.

#### DEP-03 · Existing orders' lines add up to their totals

`P1` · Ops · **Account:** — · **Needs:** DEP-02

**Steps**

1. select o.id, o.total_price, sum(oi.line_total) from orders o join orders_items oi on oi.order_id
   = o.id group by o.id, o.total_price having o.total_price <> sum(oi.line_total);

**Expected:** No rows (or only orders written down in DEP-01 whose totals never matched their lines).

### 3.2 Integer yen

#### YEN-01 · The product form takes whole yen only

`P1` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. Console › Products › Add product.
2. Type 1500.5 in Price and try to save.
3. Change it to 1500 and save.

**Expected:** Step 2: the browser refuses the value (a whole number is required) and nothing is
sent. Step 3: saved; the store shows ¥1,650 tax included.

#### YEN-02 · The API refuses a fractional price

`P1` · API · **Account:** ADMIN · **Needs:** —

**Steps**

1. Swagger: PUT /products/update/{id} on any product with price 1500.5 (the rest unchanged).
2. Swagger: PUT /ticket_types/update/{id} on any tier with price 3000.5.

**Expected:** Both 422, nothing changed. With 1500 and 3000 both succeed.

#### YEN-03 · A line that rounds differently adds up

`P1` · UI · **Account:** ADMIN, FAN, EDITOR-A · **Needs:** —

**Steps**

1. ADMIN: create a Nova product priced ¥15 (attach it to a Nova idol so Nova's console sees it).
2. FAN: add 2 to the cart, check out with the mock gateway.
3. FAN: History › that order.
4. EDITOR-A: Console › Orders, and the product's Sales.

**Expected:** The cart and checkout say ¥33. The order page shows ¥33 for the line and ¥33 total
(not ¥34). Orders and Sales show ¥33.

#### YEN-04 · Amounts are JSON integers

`P2` · API · **Account:** FAN · **Needs:** YEN-03

**Steps**

1. DevTools › Network: GET /order/fetch_placed_order, GET /products/store-page.

**Expected:** `total_price`, `price` and `line_total` are written like `33` and `1500`, never
`33.0`.

#### YEN-05 · Ticket prices are unchanged

`P1` · UI · **Account:** FAN · **Needs:** An event with an open direct-sale campaign

**Steps**

1. Note a tier's tax-included price on the event page.
2. Buy it with the mock gateway.

**Expected:** The amount charged (History › the ticket) is the same yen as shown before the deploy.

#### YEN-06 · The audit log records a ticket price change in yen

`P2` · UI · **Account:** ADMIN · **Needs:** —

**Steps**

1. Change a tier's price from 3000 to 3500.
2. Admin › Audit.

**Expected:** The `ticket_type.price_changed` event shows before 3000, after 3500 (no decimals).

### 3.3 Tickets, wins and cart

#### TKT-01 · A direct-sale ticket paid with PayPal

`P1` · UI · **Account:** FAN · **Needs:** PayPal sandbox configured on dev; an event with an open
direct-sale campaign

**Steps**

1. Buy a ticket with PayPal.
2. Approve in the sandbox.

**Expected:** Step 1: PayPal opens (not a "payment failed" message). Step 2: back on the site, the
ticket is in History as confirmed.

#### TKT-02 · A PayPal ticket left unpaid

`P2` · UI · **Account:** FAN · **Needs:** As TKT-01, another event

**Steps**

1. Buy a ticket with PayPal, and close the PayPal page without approving.
2. History.

**Expected:** The ticket is shown as awaiting PayPal payment, not as confirmed.

#### TKT-03 · A win past its deadline stops asking for payment

`P1` · UI · **Account:** a fan who won · **Needs:** A lottery won and not paid (REG-05 without step
3); database access

**Steps**

1. In SQL, set that ticket's `payment_deadline_at` one hour in the past.
2. Wait for the sweep (up to 5 minutes).
3. Open History and the lottery result page.

**Expected:** History says the payment deadline passed and the ticket expired. The result page has
no payment link. The tier's remaining count is one higher.

#### TKT-04 · A paid win doesn't ask for payment

`P2` · UI · **Account:** the winner of REG-05 · **Needs:** REG-05

**Steps**

1. Open History and the lottery result page.

**Expected:** Neither asks to pay.

#### TKT-05 · Remove a guest cart item right after login

`P2` · UI · **Account:** FAN · **Needs:** —

**Steps**

1. Logged out, add a product to the cart.
2. Log in, open the cart and remove the product. Reload.

**Expected:** The product is removed with no error, and is still gone after the reload.

### 3.4 Regression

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

#### REG-07 · PayPal sandbox: approve, then cancel

`P2` · UI · **Account:** FAN · **Needs:** PayPal sandbox configured on dev

**Steps**

1. Check out with PayPal and approve in the sandbox.
2. Check out again and cancel on PayPal.

**Expected:** Step 1: the order is paid. Step 2: the order is cancelled and the cart is kept.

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

- Tax once per order (the invoice-system rule): not built, `plans/integer-yen.md` decision 3.
- The PayPal sandbox's real declines and HTTP errors (`bugs.md` #8, #36): still open.

When this release ships, replace the cases of this page with the next release's, and keep the
setup, the accounts and the regression area.

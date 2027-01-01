# Integration test cases: release 1.7.1

English | [日本語](it-test-cases_JP.md)

Manual integration tests to run on the deployment (Render API and worker, Supabase, the frontend)
for release 1.7.1 (`CHANGELOG.md`, backend and frontend): concerts that are over or cancelled, and
the demo's next shows (`plans/concert-dates.md`, `bugs.md` #46, #47). Written 2027-01-01.

The automated suites already prove the logic (`test-coverage.md`, CI, the frontend's mocked
Playwright suite). These cases check what only a real deployment shows: the scheduled jobs on the
real worker and data, and the deployed frontend against the deployed API.

## 1. Before you start

- **URLs.** `{FRONTEND}` and `{API}` in the steps are the dev frontend and API. The API cases use
  Swagger at `{API}/docs`: copy the account's bearer token from DevTools (the `Authorization`
  header of any API request) and use **Authorize**.
- **Builds.** Backend and frontend from `develop` (or `release/1.7.1`), migration head
  `9e4a6c1f3d52` (unchanged from 1.7.0). Deploy the backend first.
- **Database access.** The DEP cases need the worker's log and Supabase SQL.
- **Recording results.** Copy the cases into a sheet with a Result column (Pass, Fail, Blocked)
  and a bug link per case; a failure goes to `bugs.md` with its case id.

| Alias | Email | Company | Role | How you get it |
|---|---|---|---|---|
| ADMIN | `admin@example.com` | — | admin | seeded |
| OWNER-A | `manager.nova@example.com` | Nova Entertainment | owner | seeded |
| EDITOR-A | inbox 1 | Nova Entertainment | editor | made in the 1.6.0 run, or invited by OWNER-A from Team |
| FAN | `alex.fan@example.com` | — | fan | seeded |

Seeded accounts use `SEED_PASSWORD` (`Password123!` by default).

**Run order:** Deployment → Concert dates → Regression. A case's **Needs**
names the cases it depends on.

## 2. Summary

| Area | Cases | P1 | What it checks |
|---|---|---|---|
| Deployment and jobs (`DEP-`) | 3 | 3 | Past concerts are completed; the demo job is off until it's turned on, and adds each show once. |
| Concert dates (`DATE-`) | 6 | 4 | Upcoming events first, new shows sell, past and cancelled concerts don't. |
| Regression (`REG-`) | 15 | 6 | The fan flows and the rest of the app still work. |
| **Total** | **24** | **13** | |

## 3. Cases

### 3.1 Deployment and jobs

#### DEP-01 · Past concerts are completed

`P1` · Ops · **Account:** — · **Needs:** Database access, the new build on the API and the worker

**Steps**

1. Wait 10 minutes after the worker starts, then read its log.
2. SQL: select count(*) from concerts where status in ('scheduled', 'on_sale', 'sold_out') and
   event_datetime < now() - interval '6 hours 15 minutes';

**Expected:** Step 1: `completed N past concert(s)`, N being the concerts that were over. Step 2: 0. Cancelled
concerts are still cancelled.

#### DEP-02 · The demo job is off by default

`P1` · Ops · **Account:** — · **Needs:** DEP-01, `DEMO_AUTO_SCHEDULE` not set

**Steps**

1. SQL: count the rows of `concerts`, wait over an hour, count again.

**Expected:** The same number.

#### DEP-03 · The demo job adds the next shows once

`P1` · Ops · **Account:** — · **Needs:** DEP-02

**Steps**

1. Set `DEMO_AUTO_SCHEDULE=true` on the **worker** and let it restart.
2. After an hour, read its log and list the concerts by date.
3. Look again an hour later.

**Expected:** Step 2: `scheduled N new demo show(s)`; each seeded concert with a direct sale that is over has one
new show, 5 to 10 weeks ahead, and the old rows are unchanged. Step 3: nothing more was added.

### 3.2 Concert dates

#### DATE-01 · Upcoming events come first

`P1` · UI · **Account:** logged out · **Needs:** DEP-03

**Steps**

1. Open Events, then a group that has past and upcoming events.
2. Switch the language to Japanese.

**Expected:** Upcoming events soonest first, then **Past events** latest first, each marked Completed (or
Cancelled). The same in Japanese.

#### DATE-02 · A new show sells

`P1` · UI · **Account:** FAN · **Needs:** DEP-03

**Steps**

1. Open a show added by DEP-03 and buy a ticket with Mock › approve.
2. Open another one and enter its lottery.

**Expected:** Both work. A fan who had a ticket for the old show can buy one for the new show.

#### DATE-03 · A past concert can't be bought through the API

`P1` · API · **Account:** FAN · **Needs:** DEP-01, the id of a past concert's direct-sale tier

**Steps**

1. Swagger: POST /tickets/checkout with that tier and its tax-included price.

**Expected:** 400 `not_on_sale`. No ticket in History.

#### DATE-04 · A cancelled concert stops selling

`P1` · UI, API · **Account:** OWNER-A, FAN · **Needs:** An upcoming Nova concert with an open direct sale and lottery

**Steps**

1. OWNER-A: set the concert to cancelled.
2. FAN: open its page.
3. FAN, Swagger: POST /tickets/checkout for its direct-sale tier.

**Expected:** Step 2: cancelled, nothing to buy. Step 3: 400 `not_on_sale`. With `DEMO_AUTO_SCHEDULE` on, the
show doesn't come back before its date.

#### DATE-05 · The concert starts while the fan is paying

`P2` · UI · **Account:** ADMIN, FAN · **Needs:** A show added by DEP-03 (only an admin can change the date of a
concert that's on sale)

**Steps**

1. ADMIN: move the concert to 3 minutes from now.
2. FAN: open the purchase page at once, go to the last step, wait until the start time, then confirm.

**Expected:** The purchase is refused with a message that the ticket isn't on sale. No charge, no ticket.
Within about an hour the demo job adds the show's next date.

#### DATE-06 · The draw is refused after the start

`P2` · API · **Account:** OWNER-A · **Needs:** A past Nova concert with an undrawn lottery

**Steps**

1. Swagger: PUT /concerts/lottery-draw/{id}.

**Expected:** 400 `concert_closed`.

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

- Refunds for tickets sold before a cancellation: not built.
- Drawing the demo's lotteries: a manager has to do it.
- The PayPal sandbox's real declines and HTTP errors (`bugs.md` #8, #36): still open.

When this release ships, replace the cases of this page with the next release's, and keep the
setup, the accounts and the regression area.

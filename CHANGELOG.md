# Changelog

English | [日本語](CHANGELOG_JP.md)

The version the backend is running is `__version__` in `app/__init__.py`. The API reports it in
the `/` response and in the OpenAPI docs (`/docs`). Work lands on `develop`, and a release is one
commit on `main` named `release X.Y.Z`; there are no git tags.

**To cut a release:** move the items under *Unreleased* into a new section, set `__version__` to
the same number, run `make openapi` (the version is in `openapi.json`), then merge to `main` with
the `release X.Y.Z` commit.

Sections up to 1.4.2 were reconstructed on 2026-11-14 from the release commits on `main` and the
`develop` commits that landed before each one, so they summarize rather than list every change.
Dates are the release commit dates (JST). Bug numbers refer to `docs/bugs.md`.

## Unreleased

## 1.8.0 — 2027-01-02

**Upgrading** (deploy the backend first, then the frontend 1.8.0):

- **Migrations:** `b7c2e9d4f1a6` adds the nullable `payment.capture_started_at`.
- **Settings:** the **worker** now needs `PAYPAL_CLIENT_ID`, `PAYPAL_CLIENT_SECRET` and `PAYPAL_MODE`, the
  same values as the API. Without them it can't look up a payment, and logs an error when one waits.
- **Order:** restart the worker after the API has migrated.

### PayPal payments

- **Fixed — a fan could be charged while the order stayed `pending`** (`docs/bugs.md` #8). The seat or
  stock is reserved before PayPal is asked for the money, and a payment ends only on a definite answer.
  If the answer is lost, the webhook or a job that runs every 5 minutes asks PayPal what happened.
- **Fixed — a slow PayPal made other fans wait** (#8, #30). No row lock and no database connection is
  held while PayPal is asked, at checkout or at capture.
- **Fixed — PayPal's refusals were 500s.** A declined card fails the payment and gives the seat or
  stock back. A payment the fan hasn't approved answers 409 `payment_not_approved`.
- **Added — error code `payment_in_progress`** (409): paying again for the same thing, or cancelling,
  while an earlier payment has no answer yet.
- **Changed — the webhook** looks the order up at PayPal instead of capturing it again. It answers 502
  when PayPal can't be reached, so PayPal sends the event again.

### Lottery draw

- **Fixed — a big draw was slow** (#24). Its time grew with the square of the number of fans, while the
  concert's ticket types were locked and the worker could do nothing else. Who wins is decided as before.

## 1.7.1 — 2027-01-01

**Upgrading** (deploy the backend first, then the frontend 1.7.1):

- **Migrations:** none.
- **Status changes on deploy:** within 10 minutes the worker marks every past concert `completed`.
- **Settings:** `DEMO_AUTO_SCHEDULE` is new and off. To keep a demo's event list current, set it to
  `true` on the **worker**; the first new shows appear within about an hour.

### Concerts that are over

- **Fixed — tickets sold for concerts that are over or cancelled** (`docs/bugs.md` #46). Buying,
  lottery entry, the draw, paying for a win and the PayPal capture all refuse once the concert has
  started or been cancelled. New error code: `concert_closed`.
- **Fixed — concerts end by themselves** (#47): the worker marks them `completed` 6 hours after they
  start.
- **Added — `DEMO_AUTO_SCHEDULE`** (off by default): a demo site adds the next show when a seeded
  concert is over. Set it on the worker.
- **Changed — seeds:** each direct sale closes when its concert starts.

## 1.7.0 — 2026-12-23

**Upgrading** (deploy the backend first, then the frontend 1.7.0, whose order page reads the new
`line_total`; the frontend 1.6.0 keeps working in between):

- **Before deploying, run the read-only pre-check** in `docs/plans/integer-yen.md` on production. All
  zeros means the migrations change no values. A product with no price, or a price that rounds to
  zero, makes `9e4a6c1f3d52` fail, so fix those rows first.
- **Migrations:** `alembic upgrade head` runs three, ending at `9e4a6c1f3d52`:
  - `7c2e4a9d1b30`: money columns to whole yen
  - `8d3f5b0e2c41`: `orders_items.line_total`, backfilled so each order's lines add up to its total
  - `9e4a6c1f3d52`: `products.price` `NOT NULL` and above zero
- **Settings:** none added or changed. The worker stays at one instance.
- **API changes clients may notice:** amounts are JSON integers, and a fractional `price` is a 422.
  `POST /profile/make-admin` and `/profile/create-manager` are still deprecated and still work; 1.6.0
  announced their removal for this release, and it moves to a later one.

### Money in whole yen

- **Changed — money is whole yen.** Every price and total is an integer number of yen in the database
  and the API. `price` fields take whole yen only (`1000.0` is still accepted, `1000.5` is a 422, at
  most ¥10,000,000), and amounts come back as JSON integers (`1000`, not `1000.0`). `products.price`
  is `NOT NULL` and above zero.
- **Added — `line_total` on order items.** What was charged for the line, tax included. Totals on the
  manager's orders page and product sales are summed from it.
- **Fixed — order lines didn't add up to what was charged** (#44). Lines were shown as the taxed unit
  price times quantity, while checkout taxes each line: 2 x ¥15 was charged ¥33 and shown as ¥34.
  Existing orders are backfilled so their lines add up to their totals.

### API schema

- **Added — `openapi.json`, the committed API schema.** The frontend generates its types from it.
  `make openapi` rewrites it, and CI fails when it doesn't match the app.
- **Changed — every route declares its response model**, and the schema marks every response field as
  required, since all of them are always sent. The JSON itself is unchanged.
- **Docs — an unpaid PayPal ticket is `pending_payment`.** `api-spec.md` said `pending`, which no ticket
  is, and the frontend followed it (fixed in the frontend 1.7.0).

### Seed scripts

- **Fixed — the seed scripts crashed on an empty database** (#45). A lottery's closing date was fixed
  at 15 December 2026. Dates are now relative to the day the script runs.

## 1.6.0 — 2026-12-22

**Upgrading** (deploy the backend first, then the frontend 1.6.0, which reads the new
permissions from `/profile/me`):

- **Migrations:** `alembic upgrade head` runs ten, ending at `1a6d3f8c2b47`:
  - `b7d1f5a9c3e2`, `c9e3a7b1d5f4`: analytics outbox and the `analytics` schema
  - `33f46beaa058`, `5923efdf2e5a`, `7844a3f619ea`: company roles. The backfill makes every manager
    with a company an `editor` (same access as before) and clears `company_id` on anyone who isn't
    a manager (a manager promoted to admin loses it; the downgrade can't restore it). Then two
    `CHECK` constraints hold that shape.
  - `108c4483375a`, `4dec1d3469bc`, `cabcc08c0e0e`: `RESTRICT` instead of `SET NULL`/`CASCADE` when a
    company is deleted, and `management_companies.is_active`
  - `0f0df8bcf162`, `1a6d3f8c2b47`: company invitations and the audit log
- **After the deploy, name an owner for each company** (`PATCH /admin/users/{id}` with company role
  `owner`, or `POST /admin/companies/{id}/invitations`). Until then no company has one, so
  invitations and team management are unused; existing managers keep working as editors.
- **Worker:** keep it at **one instance**. Its embedded Beat now runs three jobs: the lottery-win
  expiry sweep (5 min), the analytics ETL (60 s) and the audit prune (daily).
- **Settings (all optional, defaults shown):** `MAX_CONCURRENT_REQUESTS=32`,
  `REQUEST_QUEUE_TIMEOUT_SECONDS=10`, `LOTTERY_SWEEP_INTERVAL_SECONDS=300`,
  `ANALYTICS_ETL_INTERVAL_SECONDS=60`, `AUDIT_RETENTION_DAYS=90`, `AUDIT_PRUNE_INTERVAL_SECONDS=86400`,
  `INVITATION_EXPIRE_DAYS=7`.
- **API changes clients may notice:** 403 for another company's record is `other_company`;
  `POST /products/add_product` and `/products/bulk_products` are admin-only; `POST
  /profile/make-admin` and `/profile/create-manager` are deprecated and go in the next release; any
  503 can be `server_busy` during a spike.

### Added

- **Added — permissions in `/profile/me` and in 403s.** `GET /profile/me` adds `company` (`id`, `name`,
  `role`, `is_active`) and `permissions`, the list of what the account may do; show staff UI from it
  instead of role strings. A 403 for a missing permission adds `permission` to the body. `api-spec.md`
  names each staff route's permission and carries the role → permission matrix.
- **Added — the audit log.** Changes to access and money (invitations, members, accounts, companies,
  ticket prices, the lottery draw, shipping overrides, admin ticket edits) write an event with the
  actor, the company and the changed fields, in the same transaction. Admins read every event at
  `GET /admin/audit`; owners read their company's at `GET /companies/me/audit`. Events are kept 90
  days (a daily job on the worker). Migration `1a6d3f8c2b47`.
- **Added — invitations and company teams.** An owner invites people to their company by email
  with a role (`/companies/me/invitations`, 7-day single-use links to `/invite/accept`), and lists,
  re-roles and removes members (`/companies/me/members`). The invitee previews and accepts the
  invitation (`/invitations/preview`, `/invitations/accept`, public, IP-limited), which creates a
  verified manager account. The invite response doesn't reveal whether an email is registered.
- **Added — admin user management.** `GET /admin/users` (search, filters, pages) and `PATCH
  /admin/users/{id}` (activate/deactivate, company role, promote to admin / demote to fan); admins
  invite a company's first owner with `/admin/companies/{id}/invitations`.
- **Added — company roles.** A manager is now an `owner`, `editor` or `viewer` of their company
  (`users.company_role`, shown in `/profile/me`). A viewer reads the console and sales numbers but
  never a buyer, and changes nothing. Every existing manager becomes an editor (the same access as
  before); `POST /profile/create-manager` takes an optional `company_role`, default `editor`.
- **Added — company deactivation.** `PATCH /management_companies/deactivate/{id}` and `/activate/{id}`
  (admin). A deactivated company's managers get 403 `company_inactive` on every staff route; public
  pages are unchanged. `ManagementCompanyRead` gains `is_active`.
- **Added — analytics pipeline.** Paid tickets and orders, lottery entries and draw outcomes are
  recorded in a `domain_events` outbox in the same transaction, applied exactly once by a worker
  ETL (every 60 s) to fact tables in a new `analytics` schema, and served by
  `GET /analytics/concerts/{concert_id}` (manager of the company or admin). Migrations
  `b7d1f5a9c3e2`, `c9e3a7b1d5f4`.
- **Added — unpaid lottery wins expire on a schedule.** Every `LOTTERY_SWEEP_INTERVAL_SECONDS`
  (default 5 minutes) the worker expires wins past their payment deadline and gives the seat back,
  instead of only when the fan came back. The worker now runs Celery Beat embedded (`--beat`);
  keep it at one instance.
- **Added — the load-test tool (`benchmark/`) is finished:** rate-limit, cached-read and
  checkout-contention scenarios with pass/fail checks, a seed/check script, and `run_local.sh`
  against a throwaway stack. It found #38: about 50 simultaneous authenticated requests stall the
  API for 10 s or more (fixed in this release, below).

### Changed

- **Changed — another company's record is refused with `other_company`.** A manager who holds the
  permission but reaches another company's resource, or a platform-owned one, now gets 403 with code
  `other_company` and no `permission` (it was `forbidden` naming a permission the caller holds, which
  the frontend showed as "You need the … permission"). `permission` now only ever names a missing
  permission.
- **Changed — a company with people in it keeps an owner.** Removing, demoting, deactivating,
  promoting or deleting a company's last active owner is refused with 409 `last_owner` while it has
  other active members or a live invitation; this includes `DELETE /profile/delete` and
  `make-admin`. Any account change now ends that user's sessions.
- **Changed — the database refuses deleting a company that has managers or concerts** (`ON DELETE
  RESTRICT`), and refuses a company without a role, or a role on anyone but a manager (two `CHECK`
  constraints). Migrations `33f46beaa058` to `cabcc08c0e0e`.
- **Changed — one authorization module (`app/authz`).** Every staff route declares the permission
  it needs and services check the company in one place; no behaviour changes for any caller except
  the next item. A test fails when a route that needs a logged-in user has no permission.
- **Changed — `POST /products/add_product` is admin-only (#41).** It creates a product with no
  album/merch detail, which belongs to the platform; managers create their products with
  `POST /products/add_with_detail`, which the frontend already uses.
- **Changed — ownerless products belong to the platform (#41).** A product with no album/merch
  detail is managed by admins only: managers no longer change it, attach it to an idol or group,
  or see and ship its orders, and their product and order pages leave it out.
  `POST /products/bulk_products` is admin-only.

### Deprecated

- **Deprecated — `POST /profile/make-admin` and `POST /profile/create-manager`.** Use `PATCH
  /admin/users/{id}` and invitations; both go after one release. Migration `0f0df8bcf162`.

### Fixed

- **Fixed — access holes found while planning the RBAC redesign (#39–#43).** A manager whose
  company was deleted no longer sees every company's orders and products (403 `no_company`). A
  deactivated account can't use its token, log in or refresh. Deleting a company that still has
  concerts, idols, groups or managers answers 409 `company_not_empty` instead of 500. `GET
  /tickets/{id}` is for the ticket's holder or an admin only.
- **Fixed — a burst of requests no longer stalls the API (#38).** At most
  `MAX_CONCURRENT_REQUESTS` (32) requests are worked on at once; the rest queue, and after 10 s get
  503 `server_busy`. 400 simultaneous buyers now all succeed instead of the API freezing with 500s.
- **Fixed — a late PayPal capture on a lottery win no longer leaves the payment `pending` (#37).**
- **Fixed — three old migrations' downgrades left their enum types behind**, so downgrading past
  them and upgrading again failed (`e063e15e6210`, `cc69b18aa506`, `a8b378fe0c4f`). Upgrades are
  unchanged.

### Tests and tooling

- **Tests:** the PayPal client's HTTP paths and webhook signature check, a lottery win captured
  through PayPal after its deadline, and a migration round trip (every migration down to base and
  back up) that runs with the integration suite.

## 1.5.0 — 2026-12-07

**Upgrading** (deploy the backend first, then the frontend 1.5.0):

- **Migrations:** `alembic upgrade head` runs six: `a1c5e7f9b3d2`, `b3d7f1a5c9e4`, `c5e9a3b7d1f6`
  (product soft delete, `RESTRICT` foreign keys), `e8b4d6f0a2c5` (resale-cap trigger),
  `f2a6c8e0b4d1`, `a4c8e2f6b0d3` (hashed refresh tokens). No one is logged out. Downgrading past
  `f2a6c8e0b4d1` deletes every refresh token, so everyone has to log in again.
- **Settings (optional, with defaults):** `LOG_LEVEL` (`INFO`), `REDIS_SOCKET_TIMEOUT` (`1.0`).
- **Frontend:** release 1.5.0 needs this backend: it sends `PUT /profile/change-password` with
  credentials, calls `POST /payment/paypal/cancel/{pg_order_id}`, reads `product_name`, the real
  page `count`, and the `pending` capture status. Run 1.5.0 of both together.
- **Behaviour changes users may notice:** password-reset links emailed before this release no
  longer work; changing the password signs out other devices; `PATCH /order/cancel/{order_id}`
  is gone.

### Security

- **Security — changing the password ends other sessions (#18).** Every refresh token is revoked,
  and `PUT /profile/change-password` now answers like `POST /account/refresh` (`access_token` in
  the body, new refresh cookie) so the caller stays logged in. The frontend must send it with
  credentials (`docs/frontend-tasks/password-session-and-reset-links.md`).
- **Security — password-reset links work once (#19).** The link carries a fingerprint of the
  password hash it was issued for and is refused once the password has changed. Links emailed
  before this release are refused too.
- **Security — refresh tokens are stored hashed (#20).** The table keeps only each token's SHA-256
  (`refresh_tokens.token_hash`, now with a unique index), so a copy of it can't be used to log in.
  Existing sessions were hashed in place and keep working. Migrations `f2a6c8e0b4d1`,
  `a4c8e2f6b0d3`; downgrading past them logs everyone out.

### Removed

- **Removed — `PATCH /order/cancel/{order_id}` (#14).** It cancelled paid orders with no refund or
  restock; the service function is kept, unregistered.

### Added

- **Added — logging.** The app logs through Python's `logging` instead of `print()`
  (`app/config/log_config.py`), at the new `LOG_LEVEL` setting (default `INFO`), in the same
  format under the API and, via Celery's handler, in the worker. A failed email is now logged with
  its traceback; it is still not retried.

### Fixed

- **Fixed — products are soft-deleted (#2).** Deleting a product sets `is_active = false`
  instead of removing the row, so past orders keep their lines; new
  `PATCH /products/activate/{id}`. `orders_items.product_id` and `products.category_id` are now
  `ON DELETE RESTRICT`, and a category with products can't be deleted (`category_in_use`).
  Migrations `a1c5e7f9b3d2`, `b3d7f1a5c9e4`, `c5e9a3b7d1f6`.
- **Fixed — unpaid orders can't be shipped (#26).** The ship route and the admin status override
  require a `confirmed` order (`order_not_paid`).
- **Fixed — user-keyed rate limits no longer depend on dependency order (#22).**
- **Fixed — abandoned PayPal checkouts no longer lock fans out (#12, #27).** A fan's own pending
  PayPal checkout is cancelled when they check out again (same concert for tickets, any pending
  order for the marketplace), or through the new `POST /payment/paypal/cancel/{pg_order_id}` when
  they back out on PayPal. Lottery wins keep their seat until their deadline.
- **Fixed — a Redis outage no longer takes the site down (#11).** Cached pages are built from
  Postgres, a write that committed reports success, transactional emails are best-effort (logged
  and dropped when the broker is down), and triggering the lottery draw answers 503. Redis calls
  time out after 1 s (`REDIS_SOCKET_TIMEOUT`), with one retry instead of redis-py's three.
- **Fixed — a committed lottery draw is no longer reported as failed (#25).** The draw ends at its
  commit; the task clears the cache and notifies managers of completion afterwards, each step
  logged and skipped if it fails. A failing failure notification no longer replaces the original
  error.
- **Fixed — cancelled orders no longer use up the resale cap (#13).** The 3-unit cap per product
  counts confirmed and pending orders and ignores cancelled ones (a declined payment, an
  abandoned PayPal checkout), in the checkout and in the database trigger. Migration
  `e8b4d6f0a2c5`.
- **Fixed — a PayPal capture whose goods are gone fails cleanly (#31, #33).** If the tier sold out,
  the product ran short, or the product was taken off sale after the fan approved on PayPal, the
  payment now fails, the ticket or order is released, nothing is captured, and the capture
  endpoint answers 200 with `status: "failed"` (before: a 404 that left it pending, or a capture
  of a product that was off sale).
- **Fixed — page `count` is the real total, and the manager orders page works in SQL (#23).** The
  five paginated endpoints return the number of matching rows across all pages instead of the page
  length, and the manager orders page filters, counts and pages in the database instead of loading
  every product and order id.
- **Fixed — a down Celery broker no longer hangs email and lottery-draw requests.** They fail in
  about 6 s and are logged (email) or answered 503 (draw).
- **Fixed — fan order items carry the product name (#34).** `product_name` on each order item,
  also for a deactivated product.
- **Fixed — a PayPal failure at checkout answers 502 `payment_gateway_unavailable` (#36)** instead
  of an unhandled 500; nothing is created. Capture and the webhook are not covered yet.
- **Fixed — the forgot-password per-email message is reachable (#35).** The route's per-IP limit is
  8/min instead of 3/min, so a user retrying gets `too_many_reset_requests`.
- **Fixed — a PayPal payment is confirmed only when the capture itself completed (#32).** A
  `DECLINED` capture fails the payment; a `PENDING` one leaves it pending (the capture endpoint
  answers `status: "pending"`) instead of confirming it. Captures ask PayPal for the full response.

### Operations

- Removed the temporary proxy-hops log line used to measure `TRUSTED_PROXY_HOPS`.
- `redis` restarts with `unless-stopped` in `docker-compose.yaml`.

## 1.4.2 — 2026-11-14

- **Security — IP rate limits can't be bypassed with a forged `X-Forwarded-For` (#7).** The client
  IP is read `TRUSTED_PROXY_HOPS` entries from the right (3 on Render); `ProxyHeadersMiddleware`
  removed. New per-email limits: 5 failed logins per 15 minutes, 3 password-reset requests per
  hour.
- Bug backlog re-checked against the code; items #30–#32 added.

## 1.4.1 — 2026-10-01

- `Makefile` wrapping the common Docker and dev commands.
- Study pages (`study/`) on the project's architecture and design topics.

## 1.4.0 — 2026-10-01

- **Contact page:** FAQ instant answers from the Claude API (`claude-haiku-4-5`), with the contact
  form as the fallback.
- **Security:** manager settings pages require manager/admin and are scoped by company (#29);
  shipping-address reads and writes are scoped to the owner (#28).
- **Fixed:** the resale-cap race in checkout and in its trigger.
- Empty list endpoints return `200 []` instead of `404`; error-handling refactor.
- Japanese seed script (`scripts/seed_ja.py`) and Japanese translations of the README and docs.
- More tests (money, RBAC scoping, router paths), test-coverage report, updated ERD.

## 1.3.6 — 2026-09-27

- Per-endpoint rate-limit budgets.
- Order confirmation emails fixed; code smells and a Redis bug fixed.

## 1.3.5 — 2026-09-26

- Ticket-checkout concurrency fix; PayPal capture id stored for refunds.
- Shipping-address table put to use; a round of bug fixes; bug backlog (`docs/bugs.md`) added.

## 1.3.4 — 2026-09-22 and 2026-09-23

Released twice under the same number.

- Row locking for order and lottery checkout (concurrency).
- Separate test database; cache staleness fixes; batch lottery entries.
- Lottery result page; lottery failure notifications; lottery emails replaced by in-app
  notifications.

## 1.3.3 — 2026-09-21

- Email moved from SendGrid to Resend, with new templates and a sending domain.
- Password reset by emailed link instead of a pasted token.
- Cached detail pages; error messages moved to enums; more tests.

## 1.3.2 — 2026-09-19

- Exception classes for error handling; typed response schemas instead of `{msg: ...}` dicts.
- Email notifications for checkout and ticket purchases.
- Docs and code comments rewritten.

## 1.3.1 — 2026-09-19

- Cache and rate-limiter fixes.

## 1.3.0 — 2026-09-16

- Code reorganised into domain modules, with services as classes.

## 1.2.0 — 2026-09-15

- PayPal checkout (sandbox) with capture and signed webhook.
- Ruff linting; Celery memory fixes; Render plan changed to Starter to run the worker.

## 1.1.0 — 2026-09-13

- Lottery draw and direct-sale campaigns.
- In-app notifications, polled by the frontend.
- Business-logic and fetching-performance fixes.

## 1.0.3 — 2026-09-11

- Separate admin and manager pages; orders and sales endpoints.
- Managers can't change product or event prices and times; capacity and time locks on tickets
  and concerts.
- Unit and integration tests; `render.yaml` blueprint.

## 1.0.2 — 2026-09-10

First deploy. The fork of the e-commerce boilerplate turned into the idol-ticket domain: UUID
keys, Celery and notifications, fan-only purchasing, orders and payments with tax, ticket
payments, merch products, soft-deleted groups and idols, password reset by email, CI.

# Test Coverage Report

English | [日本語](test-coverage_JP.md)

A snapshot of what the test suite covers, measured rather than estimated. It's kept separate from
`project_status.md` because it's a point-in-time report: re-run the command below and update the
tables when the numbers move meaningfully, rather than editing individual figures by hand.

**Measured:** 2027-01-02, on `fix/paypal-reconciliation` (not released).
**Result:** 1,950 passed, 0 failed, 0 skipped. **96.7% line coverage** of `app/` (7,972 / 8,244
statements), up from 94.6% (923 tests, 6,242 statements) in the 2026-09-29 snapshot. Sections 4
and 5 below keep that snapshot's "what each suite proves" and update what is still uncovered; its
before/after numbers are historical.

## 1. How it was measured

The same way CI's `test` job runs it (`.github/workflows/test.yml`), locally:

- PostgreSQL 16 and Redis running locally; `DATABASE_URL` pointing at a scratch database. The
  suite never touches it directly: `tests/conftest.py` redirects every connection to
  `<name>_test`, and `tests/integration/conftest.py` drops, recreates and migrates that database
  (`alembic upgrade head` from empty) once per session.
- Dummy values for the JWT/Resend secrets. No test sends email or reaches PayPal.
- Command: `pytest --cov=app --cov-report=term-missing`. For this run the suite was split into eight
  parts, each with its own database, and the coverage files combined.

This is **line coverage only**. Branch coverage isn't enabled (`--cov-branch`), so a line with an
`if` that only ever ran one way still counts as covered.

## 2. Totals

| Suite | Tests | Line coverage on its own | Needs Postgres? |
|---|---:|---:|---|
| `tests/unit` | 1,089 | 76% | No (mocked `Session`, `fakeredis`) |
| `tests/integration` | 861 | 91% | Yes (real Postgres; Redis is `fakeredis`) |
| **Both** | **1,950** | **96.7%** | |

Each suite reaches its figure alone: the unit suite 76% (it was 66% on 2026-09-29), the
integration suite 91%. Routers, real SQL and DB triggers are exercised mostly by the integration
suite, so the unit suite alone stays lower. The two are complementary.

## 3. By package

| Package | Statements | 2026-09-29 | Now |
|---|---:|---:|---:|
| `app/services` | 3402 | 96.9% | 97.7% |
| `app/router` | 1820 | 86.2% | 90.2% |
| `app/schema` | 1071 | 99.5% | 99.6% |
| `app/db` | 646 | 100.0% | 100.0% |
| `app/cache` | 428 | 98.8% | 98.1% |
| `app/utils` | 253 | 85.1% | 100.0% |
| `app/authz` | 195 | — (new) | 98.5% |
| `app/exception` | 174 | 100.0% | 99.4% |
| `app/tasks` | 115 | 100.0% | 100.0% |
| `app/config` | 62 | 100.0% | 100.0% |
| `app/deps` | 42 | 100.0% | 100.0% |
| `app/middleware` | 28 | — (new) | 100.0% |
| `app/celery_app`, `app/__init__` | 8 | 100.0% | 100.0% |
| **Total** | **8244** | **94.6%** | **96.7%** |

`app/db` and `app/schema` are near 100% mostly because model and schema modules are declarative
and execute at import. Their coverage says little about correctness; the trigger and constraint
behavior behind them is what the integration tests below check.

## 4. What the 2026-09-29 pass added, and what each suite proves

(Historical: the files and numbers below are that pass's. What has been added since is at the
end of this section.)

Files that moved by 5 points or more:

| File | Before | After |
|---|---:|---:|
| `app/utils/email_sender.py` | 0.0% | 100.0% |
| `app/tasks/lottery.py` | 0.0% | 100.0% |
| `app/tasks/example.py` | 0.0% | 100.0% |
| `app/tasks/email.py` | 0.0% | 100.0% |
| `app/utils/storage.py` | 37.9% | 100.0% |
| `app/router/talent/idol.py` | 43.4% | 100.0% |
| `app/router/marketplace/products.py` | 45.8% | 99.3% |
| `app/router/talent/group.py` | 47.9% | 100.0% |
| `app/router/marketplace/shipping.py` | 57.1% | 100.0% |
| `app/exception/db_triggers.py` | 59.5% | 100.0% |
| `app/services/marketplace/order_service.py` | 60.1% | 95.9% |
| `app/services/marketplace/product_service.py` | 59.4% | 94.9% |
| `app/router/events/concert.py` | 63.2% | 97.4% |
| `app/router/events/ticket.py` | 65.5% | 90.8% |
| `app/router/marketplace/order.py` | 74.7% | 88.6% |
| `app/cache/rate_limit.py` | 82.4% | 94.1% |
| `app/services/events/ticket_service.py` | 83.4% | 94.7% |
| `app/schema/marketplace/products.py` | 91.8% | 100.0% |

### Integration (real HTTP + Postgres unless noted)

- **`events/test_won_ticket_checkout.py`**: `checkout_won_ticket` called at the service level,
  one `Session` per call, like the other race tests. Sequential cases: paying leaves
  `sold_quantity` untouched (the draw already counted the seat), a declined payment leaves the
  ticket payable for a retry, and it rejects another fan's ticket, a direct-sale ticket, an
  already-paid ticket, a wrong amount and a reused idempotency key. Past the deadline, the ticket
  expires and releases its seat. **Races**: a double submit pays exactly once; the same
  idempotency key twice records one payment; three concurrent attempts past the deadline release
  the seat exactly once (`sold_quantity` 1 → 0, never -1 or -2).
- **`marketplace/test_order_fulfillment.py`**: fan cancel (only while `pending`/`processing`,
  only their own order), the manager Ship button scoped by company through
  `album_details`/`merch_details` (mixed-company orders, ownerless products, admin override,
  terminal statuses), the `order_shipped` notification, the admin shipping-status override
  (cannot revive a cancelled order), and the manager orders page. A manager only sees their own
  company's line items and totals and can't widen that with `?company_id=`.
- **`marketplace/test_resale_cap_concurrency.py`**: the resale cap under concurrency, at the
  service level. Two checkouts by one fan who already owns 2 units are both queued on a held
  product lock before release; exactly one lands and the loser is rejected by `checkout`'s own
  check, not the trigger. Three different fans buying the full cap concurrently all succeed.
  Two raw transactions inserting order lines for the same fan and product (no product lock)
  prove `fn_enforce_resale_cap`'s advisory lock alone keeps the total at or under the cap.
- **`marketplace/test_product_management.py`**: create-with-detail (album/merch) scoped to the
  manager's company, deactivated-owner and missing-reference rejection, invalid detail
  combinations, image upload into a temp dir, image replace/update/delete scoping, all-or-nothing
  bulk add, the manager pages (a manager's `company_id` is ignored in favour of their own; the
  form page's idol/group pickers are scoped too), sales history, and artist
  resolution/recommendations on the product detail page.
- **`marketplace/test_shipping_addresses.py`**: ownership on every by-id read and write. This
  suite found a real IDOR (`project_status.md` §4 item 47, fixed in the same branch); 5 of its 10
  tests fail against the pre-fix code.
- **`talent/test_idol_group_management.py`**: idol/group create, update, soft delete, reactivate
  and image upload for owning managers and admins; cross-company 403s; group-in-another-company,
  deactivated-group and unknown-color validation; inactive rows disappearing from public reads;
  the manager idol/group settings pages returning only the manager's company (every company for
  an admin).
- **Manager settings pages** (`test_permissions.py::test_manager_settings_page_role_gate`): all
  seven `manager-*-page` reads return 401 without a token, 403 for a fan and 200 for a manager or
  admin. The company scoping of each is checked in the suite for its domain (above and below).
- **`events/test_ticket_and_concert_endpoints.py`**: which service exception maps to which status
  code for both ticket checkouts and the admin manual issue, `/tickets/mine`, per-viewer
  personalization on the concert detail page (guest vs. holder vs. other fan), performer
  assign/remove scoping, the lottery-draw trigger (enqueues the Celery task, notifies managers),
  and the manager events page returning only the manager's concerts (venues stay shared).

Shared fixture: **`tests/integration/_seed.py`** (`seed`, registered in
`tests/integration/conftest.py`) inserts rows directly, mints a JWT for any role, and tears down
with bulk `DELETE`s in reverse order. Postgres' `ON DELETE CASCADE` then also removes rows a test
created through the API. The existing "empty table returns an empty list" tests (e.g.
`test_idols.py::test_list_idols_empty`) still pass after these suites run, which checks that the
cleanup is complete.

### Unit

- **`test_tasks.py`**: the three Celery tasks run in-process. For the lottery draw task: success
  returns a JSON-safe dict; on failure it rolls back, notifies managers (or skips that if the
  concert is gone), re-raises, and always closes the session.
- **`test_email_sender.py`**: `DEBUG` prints instead of sending; the Resend payload; a delivery
  failure is logged, not raised.
- **`test_db_triggers.py`**: every trigger/constraint message maps to its typed exception and HTTP
  status; `diag.message_primary` is preferred; unknown DB errors come back unchanged; the
  commit/flush helpers always roll back.
- **`test_storage.py`** (extended): local backend writes and the size-limit cleanup; S3 backend
  with a mocked boto3 client (upload, size limit, missing bucket, all three public-URL shapes);
  `get_storage()` backend selection and caching.

### Since then

- **Authorization**: `tests/unit/test_authz.py`, `tests/unit/test_route_permissions.py`,
  `tests/integration/test_api_contract.py`. The role → permission matrix, `authorize` and
  `scope_for`; drift tests that every gated route's heading in `api-spec.md` names its gate's
  permission and that the spec's matrix matches `app/authz/roles.py`; `/profile/me` per role and
  the 403 body (`forbidden` naming a missing permission, `other_company` naming none).
- **Invitations and teams**: `tests/integration/identity/` (`test_invitations.py`,
  `test_team_members.py`, `test_team_concurrency.py`). The invite → accept round trip, role
  changes, removal, and the last-owner rule, including concurrent changes.
- **Audit log**: `tests/unit/test_audit.py`, `tests/integration/shared/test_audit_log.py`. Events
  written in the same transaction as the change, the read routes, and the 90-day prune task.
- **Analytics**: `tests/integration/test_analytics.py` (28). The outbox event from every payment
  path, the exactly-once ETL (concurrent runs, a failure mid-batch, rebuild), Japan days, and the
  report's scoping and numbers.
- **Unpaid-win sweep**: `tests/integration/events/test_lottery_expiry_sweep.py` (19). Expiry and
  seat release, payment cancellation, races with late payments, batching and cache failures.
- **PayPal**: `tests/unit/test_paypal_client.py` and `test_paypal_client_http.py` (the HTTP paths
  and the webhook signature check), and `tests/integration/marketplace/test_paypal_decline.py`,
  `test_abandoned_paypal.py`, `test_paypal_capture_unavailable.py`. `test_paypal_reconciliation.py` and
  `test_paypal_crashes.py` use a fake PayPal with its own books (`_paypal.py`): lost answers, races, a
  process stopped at four points, and random sequences of events, after which both sides must agree.
- **Whole yen**: `tests/unit/test_money.py`, `tests/integration/marketplace/test_integer_yen.py`,
  `tests/integration/test_migrations.py`. Tax arithmetic, fractional prices refused, integer JSON,
  lines that add up to the order, and the migrations' rounding and backfill.
- **The API schema**: `tests/unit/test_openapi.py`, `tests/integration/test_response_shapes.py`. The
  committed `openapi.json` matches the app and every route has a response model.
- **Seed scripts**: `tests/integration/test_seed_scripts.py`. Both run on an empty database.
- **Concerts that are over**: `tests/integration/events/test_closed_concerts.py`,
  `test_complete_past_concerts.py` and `test_demo_schedule.py`. Every sales path refuses a started,
  completed or cancelled concert; the job that completes concerts; the demo's next shows, over a
  simulated year.

## 5. What's still not covered

Files under 90%:

| File | Coverage | Missed statements |
|---|---:|---:|
| `app/router/talent/idol_color.py` | 56.5% | 20 |
| `app/router/talent/position.py` | 63.9% | 22 |
| `app/router/marketplace/merch_detail.py` | 69.8% | 16 |
| `app/router/events/lottery_campaign.py` | 70.0% | 18 |
| `app/router/events/ticket_type.py` | 70.9% | 16 |
| `app/router/marketplace/genre.py` | 71.4% | 14 |
| `app/router/marketplace/category.py` | 74.4% | 10 |
| `app/router/events/lottery_entry.py` | 76.0% | 12 |
| `app/router/events/direct_sale_campaign.py` | 76.7% | 14 |
| `app/router/marketplace/album_detail.py` | 81.1% | 10 |
| `app/router/shared/inquiry.py` | 82.4% | 3 |
| `app/services/events/lottery_entry_service.py` | 85.3% | 15 |

- **The small CRUD routers** (idol colors, positions, merch and album details, campaigns, ticket
  types, genres, categories, lottery entries): their services are unit-tested and their role gates
  are integration-tested, but most of what is missed (about 70% of the 155 statements in these
  eleven routers) is the **success path over HTTP**: the service call, the cache clearing after
  it, and the `return`. An add, update or delete that succeeds is mostly never sent through the
  router; the remaining lines are the `except ServiceError → HTTPException` mappings. This is the
  largest gap left.
- **`lottery_entry_service.get_draw_results_for_concert`** and its route
  (`GET /lottery_entries/concert/{id}/results`): the draw-results read has no success-path test at
  either level.
- **`order.py`**: down to two lines, the defensive 403 when the scope is "none" (the route gate
  refuses first) and the 404 of `single_placed_order`.
- **PayPal against the real sandbox**: `paypal_client.py` is now at 100% line coverage with
  mocked HTTP responses, and a fake PayPal stands in for the rest. The real sandbox is only checked by hand
  (`it-test-cases.md` §2); a real webhook delivery hasn't been seen yet (`project_status.md` §7).

## 6. Limits of these numbers

- Coverage shows which lines ran, not that the assertions around them are right. The shipping
  IDOR in §4 is the example: `shipping_service.py` was already at 100% line coverage from
  mocked-`Session` unit tests while any fan could delete anyone's address.
- Redis is `fakeredis` in both suites, so rate-limit and cache behavior is checked against its
  implementation, not a real Redis server.
- This run was local. CI runs the same command on GitHub Actions against `postgres:16`, but
  these numbers come from the local run, not a CI artifact.

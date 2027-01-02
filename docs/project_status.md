# Project Status

English | [日本語](project_status_JP.md)

A snapshot of what's built, what's verified, and what's still open — read this before assuming
something exists or is finished. `database-design.md` (same folder) is the schema/business-logic
design; `architecture.md` is how the code is organized; this file is the "where are we right
now" layer, and the one most likely to go stale — update it whenever a feature actually lands or
a known issue gets fixed, don't let it drift into aspirational state.

## 1. Current migration state

**Chain head: `9e4a6c1f3d52`** (`products_price_not_null_positive`, §4 item 82) — 84 migrations, one linear
chain, no branches. Each migration after `c5e9a3b7d1f6` is described with its item in §4;
CI applies the whole chain from empty on every push. The rest of this section is older history:
`a1c5e7f9b3d2`, `b3d7f1a5c9e4` and `c5e9a3b7d1f6` (item 51 in §4) were applied to a local Postgres by the integration suite's `alembic upgrade head`
from empty, and round-tripped once by hand (downgrade to `d4a7c9e2f1b5`, upgrade to head); not yet
applied to Supabase. CI runs `alembic upgrade head` from empty against Postgres 16 on
every push/PR, then the full test suite; the chain through `b8e2d4f6a1c3` passed there on
`develop` (2026-09-29, CI run 131). Not yet re-applied to Supabase. Up through `a3f7c9e2b6d4` (`add_password_reset_to_notification_type`),
applied and confirmed against a real Postgres instance: `alembic upgrade head` ran clean from
empty, `alembic current` reported the head revision, and the `notifications` table/enum matched
the models. The notification feature was also exercised over real HTTP end to end (password reset
→ notification created → read → unread-count clears), and the per-route rate limiter was confirmed
firing under load (a 30/60s budget returns `429` past the 30th request). The app is now also
deployed against a real Supabase Postgres (§3) — migrations run clean there through the current
head. `54347349d0f2` and `bfadb696c92a` (item 5's schema-type fix) have only been verified
statically (`py_compile`, `alembic`'s own revision-chain check) so far, not yet re-run against
Supabase. `c7f2a4d8e1b5` and `d3a9e5f1c8b7` *were* re-run against a throwaway Postgres database
(the seed/verification pattern used throughout this doc): `alembic upgrade head` from empty landed
clean each time, and `enum_range(NULL::notification_type_enum)` confirmed `lottery_draw_triggered`/
`lottery_draw_failed` present — see the Notifications bullet in §2 below for the three new
producers these added. `d3a9e5f1c8b7`'s producer specifically was exercised past just the enum:
calling `draw_lottery_task` directly against that same database with a concert whose lottery
campaign hadn't closed yet confirmed the `BadRequestError` propagates and the `lottery_draw_failed`
row lands, in one run. `7c7c3f5e19fc` (`add_lottery_draw_completed_to_notification_type`),
`e4f8b2a6c9d1` (`drop_album_details_cover_image_url`), and `f1a7c3e9b5d2`
(`add_order_shipped_to_notification_type`, this session's shipping-status work, item 43), and
`a9d3f5b7c1e2` (`unique_shipping_status_order_id` — adds a unique constraint, item 43)
have only been verified statically (`py_compile`, `alembic`'s own revision-chain check) so far — Docker
Desktop's engine was unreachable at the time. **Since run live (2026-09-25):** the integration
suite's `alembic upgrade head` from empty applied all four cleanly (235/235 tests passed).

All 18 domain tables from `database-design.md` plus the pre-existing e-commerce tables are
migrated. `schema.sql`, cited throughout `database-design.md` as "the reference DDL," doesn't
exist as a file in this repo — every migration was written directly against the design doc, not
transcribed from a DDL file. Generate one from the live migrations/models if it's ever needed.

Every primary/foreign key is a UUID, not a sequential integer, for enumeration resistance. This
touches every model, migration, schema, router/service id parameter, JWT `sub` claim handling, and
the product-list Redis cache (`p.id` is stringified before `msgpack.packb`, since msgpack has no
native UUID type).

The `lightstick_details` → `merch_details` rename (`b60aec9ffc02`) initially missed 5
Postgres-auto-named constraints (the primary key and all 4 foreign keys, never explicitly named in
the original migration) since `ALTER TABLE ... RENAME TO` doesn't touch constraint names —
`133d9b4f9d17` renames the rest. See `database-design.md` §3.17.

## 2. What's built

- **Identity/RBAC**: `users.role`/`company_id`, `management_companies`, and `app/authz`: every
  staff route declares a permission, services check the company with `authorize`, lists use
  `scope_for` (§4 item 74; the redesign's later phases are in `plans/rbac-redesign.md`). `UserOut` returns `role`/`company_id`. Admins can create a
  `role="manager"` account tied to a company directly via `POST /profile/create-manager`.
- **Talent**: `groups`, `idols`, `idol_colors`, `positions`/`idol_positions` — full ORM + schema +
  service + router, company-scoped CRUD.
- **Events & ticketing**: `venues`, `concerts`/`concert_performers`, `ticket_types`,
  `lottery_preferences`, `lottery_campaigns`, `lottery_entries`, `direct_sale_campaigns`,
  `tickets` — full ORM + schema + service + router. Tickets are created three ways: the lottery
  draw (§8), direct-sale checkout (`POST /tickets/checkout`, §5), and an admin-only manual issue
  (`POST /tickets/add`, a stopgap kept for support/testing).
- **Marketplace**: `categories.is_resale_capped`, `album_details`, `genres`/`album_genres`,
  `merch_details` — full ORM + schema + service + router.
- **Image uploads**: `idols.profile_image_url` / `products.image_url`, a local/S3 storage
  abstraction (`app/utils/storage.py`), inline upload on creation plus a dedicated
  `POST /{domain}/{id}/image` to replace one later. Full detail: `database-design.md` §9.
- **Seed data** (`scripts/seed.py`): idempotent — 3 management companies, 8 users, 25 idols across
  5 groups + 3 solos, 6 venues, 6 concerts, 18 ticket types (lottery + direct sale), 5 categories,
  a 20-item marketplace, 2 lottery campaigns with preferences/entries, 1 manually-issued ticket.
  Idol portraits and product covers are procedural placeholder art pushed through the real
  `get_storage().save()` pipeline — see `tests/fixtures/README.md`. `scripts/seed_ja.py` is a
  Japanese-language alternative with the same structure (reuses `seed.py`'s helpers; lookup keys
  like colors/positions/genres/categories and fixture filenames stay English). The two are
  mutually exclusive per database — each skips if either sentinel company exists.
- **Notifications** (`app/db/models/shared/notification.py`): a `notifications` table
  (`database-design.md` §3.19) covering 12 event types, one nullable FK per referenced entity kind.
  Producers fire inline (no cron/Beat job): `order_service.checkout()`,
  `ticket_service.checkout_ticket()`/`checkout_won_ticket()`, `user_service.verify_rtoken()`,
  `lottery_draw_service.draw_lottery()` (`lottery_result` for every winner and loser, plus a
  payment reminder for winners, fired at draw time rather than on a schedule closer to the
  deadline; `draw_lottery_task` then calls `concert_service.notify_managers_of_draw_completion()`
  for `lottery_draw_completed` after the draw's commit, best-effort — every manager at the
  concert's company, not just whoever triggered it),
  `lottery_entry_service._stage_entry()` (`lottery_registered`, fired the moment a fan's entry is
  staged — shared by the single and batch apply endpoints, same commit as the entry itself),
  `concert_service.notify_managers_of_draw_trigger()` (`lottery_draw_triggered`, fired from the
  `PUT /concerts/lottery-draw/{id}` router the moment a manager/admin presses draw — every manager
  at the concert's own company gets one, not just whoever clicked, since the draw itself is
  fire-and-forget onto a Celery worker and this is the only record any of them get that one is now
  in flight), `concert_service.notify_managers_of_draw_failure()` (`lottery_draw_failed`,
  called from `draw_lottery_task`'s own `except Exception` block in `app/tasks/lottery.py` —
  rolls back, notifies the same audience as the trigger notification, then re-raises the original
  exception so the task still surfaces as a Celery `FAILURE` rather than silently looking like a
  success; see §8's updated Notifications note), and `order_service.ship_order()`
  (`order_shipped`, fired from `PATCH /order/{order_id}/ship` — the manager-facing "Ship" button,
  §4 item 43 — to the order's own buyer, same commit as the status flip to `"shipped"`). Every
  write lands in the same commit as the event it describes. Fan-facing API:
  `GET /notifications/mine`, `GET /notifications/unread-count` (polled, no WebSocket/SSE layer),
  `POST /notifications/{id}/read`, `POST /notifications/read-all` — self-scoped, rate-limited.
  `event_reminder` still has no producer. `notifications.status`/`sent_at`
  sit at `pending`/`null` forever regardless — that pair tracks a push-to-inbox step this table
  itself doesn't drive (see Email dispatch below, a separate path).
- **Inquiries (contact form, お問い合わせ)**: `POST /inquiries/submit`, open to guests (a
  logged-in sender is linked via `user_id`). Every inquiry is saved to an `inquiries` table
  (`database-design.md` §3.20) and a confirmation is emailed to the address given, through the
  same Celery `send_email` task as every other email. Two anti-abuse choices, since the email goes
  to whatever address is typed: the confirmation never includes the user's own text (only the
  topic label and a reference id), so the form can't be used to send arbitrary content from our
  address; and one address gets at most 3 confirmations per hour
  (`InquiryService.CONFIRMATIONS_PER_ADDRESS`), with the route itself limited to 3 submissions per
  10 minutes per user or IP. Over the per-address cap, the inquiry is still saved and only the
  email is skipped. Known gaps: two simultaneous submissions to the same address can both pass
  the cap check (not money-critical, accepted); `+tag` aliases count as separate addresses; and
  **there's no staff-facing read path yet** — inquiries are only visible in the database, and
  nobody is notified when one arrives. Verified by 8 unit tests and the full unit suite
  (475/475), plus `import main` confirming the route registers; the migration and suite have
  since passed in CI against Postgres (§1). Not yet sent through Resend for real, and there's no
  integration test for the route.
- **FAQ instant answers on the contact page — implemented, not yet run against the real API**. Model: `claude-haiku-4-5`, the cheapest option, with no `effort`
  setting (Haiku 4.5 rejects it) and no prompt caching (Haiku 4.5 only caches prompts of 4,096+
  tokens, and on a low-traffic site cache writes would cost more than they save). With
  `DEBUG=true` the service logs the question and never calls Claude, matching `send_email()`.
  A cut-off (`max_tokens`) or refused answer returns "not answerable". Unit tests set `DEBUG`
  themselves and fake `_client` wherever the call path runs, so none can make a real request
  whatever `.env` says. Tone decided by the developer: cheerful and cute, with facts stated
  exactly (see §5, product personality).
  `POST /inquiries/instant-answer` (auth optional, 5 per 10 minutes per user or IP) runs
  `FaqAnswerService.answer`, which answers only from `app/content/faq.md` and returns
  `{"answerable": false}` whenever it can't help: the FAQ doesn't cover it, `ANTHROPIC_API_KEY` is
  unset, the model declined, or the call failed. It never errors, since the contact form is always
  the fallback. The Claude call (`faq_answer_service._ask_claude`) uses `messages.parse` for
  structured output into `FaqAnswer`, with the FAQ in the system prompt. `anthropic==1.8.0` added to `requirements.txt` (a dry-run install showed no
  conflicts). The FAQ holds only facts confirmed in code; refund, ticket-transfer, venue-entry,
  shipping-fee and payment-method policies are listed as TODOs in the file's header comment,
  because those aren't decided anywhere yet. Verified: 9 unit tests (484/484 unit suite), and an
  in-process HTTP call returning `200 {"answerable": false}` with no key set.
  **Japanese support**: a Japanese FAQ (`app/content/faq.ja.md`) mirrors `faq.md` entry by entry,
  chosen by a new `lang` field (`"en"`/`"ja"`, default `"en"`) on the instant-answer request; the
  two files must be kept in sync by hand. The minimum message length on both inquiry endpoints
  dropped from 10 to 5 characters, because a complete Japanese question can be shorter than 10
  (「返金できますか？」 is 8). Confirmed: full-width spaces are trimmed like normal ones,
  full-width email characters are rejected (the frontend normalizes with NFKC), and the server
  counts length in Unicode code points. **Still English-only**: the confirmation email
  (`EmailTemplate.INQUIRY_RECEIVED`, and every other transactional email) and the `422`/`429`
  error text; the frontend maps errors to its own Japanese messages instead of showing them.
  489/489 unit suite after this change.
- **Email dispatch**: every transactional email — verification link, password reset, order
  placed, ticket confirmed, lottery ticket payment confirmed, inquiry received — goes through
  `celery_app.send_task("app.tasks.email.send_email", ...)`, picked up by the worker task in
  `app/tasks/email.py`, which calls `app/utils/email_sender.py`'s Resend wrapper. Subject/body
  text for each lives in `app/utils/email_templates.py`'s `EmailTemplate` enum (`.subject`,
  `.render(**fields)`) rather than inline at each call site. Replaces the original
  `BackgroundTasks.add_task` approach (verification email only) — that wouldn't have worked from
  a Celery task's own worker process (no request-scoped `BackgroundTasks` to hang a send off of),
  which mattered when `draw_lottery` still sent win/loss email itself; it no longer does (see
  below), but the rest of the app kept the Celery-based dispatch for consistency rather than
  reverting. This is independent of the in-app `notifications` table above: both fire off the same
  triggering events, but one doesn't feed the other. **`draw_lottery` deliberately sends no email
  at all** — win and loss are in-app `lottery_result` notifications only (§8), a scope change made
  so testing the lottery flow against real seed-fan email addresses doesn't spam real inboxes on
  every draw; `LOTTERY_WON`/`LOTTERY_LOST` were removed from `EmailTemplate` since nothing
  references them anymore.
- **Celery worker** (`app/celery_app.py`, `app/tasks/`): broker + result backend on the same
  Redis instance, a separate DB index from the cache/rate-limiter. Four task modules:
  `app.tasks.lottery.draw_lottery` (manager-triggered, §8), `app.tasks.email.send_email` (every
  email dispatch above), and the periodic jobs run by Celery Beat embedded in the worker:
  `app.tasks.maintenance` (unpaid wins, §4 item 69; the audit prune; past concerts and demo shows,
  item 84; PayPal payments without an answer, item 85) and `app.tasks.analytics.run_etl` (item 71). Notification producers still fire inline; payment-deadline reminders stay open,
  see §5.
- **12 DB triggers / 8 trigger functions** enforcing the money/fairness invariants
  `database-design.md` §4 lists (fan-only purchasing, the anti-resale cap, concert
  ticket-capacity, the lottery entry cap, the preference-required check, the lottery
  preference/concert match, the album/merch mutual-exclusivity pair).
- **Machine-readable error codes** (2026-09-29): every error body is `{"detail", "code"}`;
  exceptions carry a `code` (`CodedError`), `app/exception/handlers.py` adds it to the response,
  and empty results return `200` (`[]` or an empty page object) instead of `404`. Unexpected
  exceptions return a JSON 500 (`internal_error`) that keeps its CORS headers
  (`UnhandledErrorMiddleware`), and hand-validated form models return the same 422 field-error
  list as FastAPI's own. Catalog: `api-spec.md` §0; mechanics:
  `architecture.md` §2. Additive, so existing clients reading only `detail` are unaffected.

## 3. Verification method (and its limit)

~~Most of this project has been built without a reachable live Postgres/network connection~~ —
**DONE**: the app is deployed to Render (API) with Supabase as the Postgres backend.
`alembic upgrade head` runs clean against the real Supabase instance, the deployed app is live and
reachable, and real endpoints have been exercised against it end to end — the PayPal Sandbox
checkout in §7, confirmed both locally and against this same deployed Render app, is one specific
example. The full `pytest` suite itself still runs locally against a disposable Postgres
(`tests/integration/conftest.py`), not against the deployed Supabase database — that's a separate
exercise from "the deployed app works end to end," not claimed here.

Day-to-day local development still happens without a reachable live Postgres for most changes, so
those are verified with:

1. A full `py_compile` sweep across `app/`, `main.py`, and `alembic/`.
2. An AST-based scan of every ORM model's `ForeignKey` targets and
   `relationship(back_populates=...)` pairs, confirming every FK and relationship pair resolves.
3. An AST-based scan of every intra-app `from app.X import Y` statement, confirming the imported
   name exists in its target module.

Neither exercises real SQL or a running app — a substitute for the deployment-level verification
above, not a replacement for it, for whatever a given change hasn't separately exercised there.
Locally, where a live Postgres/Redis has been reachable, verification has also gone further: a
full `pip install` + `import main` end to end, `pytest tests/unit` against real imports (not just
syntax), and for the notifications feature specifically, a full `alembic upgrade head` from empty
plus driving the feature over real HTTP (register → request a password reset → complete it →
confirm the notification through `/notifications/mine`, `/unread-count`, and `/read`) and
confirming the rate limiter under load (429s past budget). That run: 339/339 tests passed, no
regressions.

**Integration tests used to run directly against the shared dev database** — the same one
`app`/`worker`/`scripts/seed.py` use. Several tests asserted a table returns `404`/empty with zero
rows, which was only ever true against a genuinely empty database; any real seeded data made them
fail. Fixed at the root: `tests/conftest.py` now redirects `DATABASE_URL` onto a dedicated
`<name>_test` database before anything else imports `app.config.settings`, and
`tests/integration/conftest.py` drops, recreates, and fully migrates that database once per test
session. `pytest tests` is now deterministic regardless of dev-DB state and never touches real
data. `pytest tests/unit` needs no live Postgres at all — the redirect is a pure string rewrite.

**Unit coverage pass (`pytest --cov=app`, 46% → substantially higher, 213 → 393 unit tests)**:
filled in every events-domain service that had zero unit coverage (`ticket_type_service`,
`lottery_campaign_service`, `direct_sale_campaign_service`, `lottery_entry_service`,
`lottery_preference_service`, `concert_service`, `venue_service`), added `test_cache_service.py`
(previously untested despite `CacheService` being the whole caching layer — its tests run against
`tests/conftest.py`'s session-wide `fake_redis`, not a per-test mock, so a cache hit genuinely
skips the wrapped service call and a delete genuinely clears the key), added
`test_notification_service.py`, and filled in missing branches in the existing
`product_service`/`payment_service`/`shipping_service`/`user_service` test files (`get_product_detail`'s
recommendation logic, `finalize_paypal_payment`'s ticket/order branches, `verify_rtoken`, etc.).

**Deliberately not covered here**: `ticket_service.checkout_ticket`/`checkout_won_ticket` and
`order_service.checkout` — the `with_for_update()` pessimistic-locking paths behind item 1's
overselling-race fix. They're race-tested against real Postgres instead (see §5): `checkout`
in `test_orders_concurrency.py`, `checkout_ticket` in `test_ticket_checkout_concurrency.py`,
`checkout_won_ticket` in `test_won_ticket_checkout.py`.

**Integration coverage pass 2 (`pytest --cov=app` against real Postgres 16 + Redis, 85.3% →
94.6% line coverage, 745 → 923 tests, all passing)**: aimed at the RBAC/company-scoping and money paths that the first
two passes left to mocks or skipped. Added `tests/integration/_seed.py` (direct-DB fixture rows +
minted JWTs for any role, torn down with bulk `DELETE`s so Postgres' `ON DELETE CASCADE` also
removes rows the API created), HTTP-level suites for order fulfilment (cancel/ship/admin override,
company-scoped manager orders page), product management (create-with-detail scoping, image upload,
bulk add, manager pages, sales history, artist resolution), idol/group writes, shipping-address
ownership, and ticket/concert router error mapping; a service-level suite for
`checkout_won_ticket` including three race tests; and unit tests for the Celery tasks,
`email_sender`, `db_triggers` and both storage backends. Found and fixed a real bug on the way
(§4 item 47) and closed the manager-page auth gap it surfaced (item 48). Per-module numbers, what each suite proves, and the remaining gaps:
**`docs/test-coverage.md`**.

**Manual integration tests on dev** (before a release): **`docs/it-test-cases.md`** lists the
cases for the release being prepared (25 cases for 1.8.0: the migration and the PayPal job, the PayPal sandbox, and
the regression area; 9 passed on a local stack, none run on the deployment yet). They check
what only a real deployment shows (migrations and scheduled jobs on dev, real emails, the deployed
frontend against the deployed API, pre-migration data); the automated suites prove the logic.

## 4. Known issues / tech debt (fix alongside the surrounding code, not standalone)

Ordered roughly by how much each matters to the idol-ticket domain specifically. Items marked
FIXED were pre-existing bugs in the forked boilerplate, closed during this project — not
newly introduced.

1. ~~**Checkout is not one atomic transaction, and has a stock-overselling race**~~ — **FIXED**.
   `order_service.checkout()` checks the cart total and resale cap, takes one
   `ORDER BY Product.id ... with_for_update()` lock across every needed `Product` row
   (UUID-ordered, deadlock-safe), holds it through the `Order`/`OrderItem` inserts and
   `create_payment()` (non-committing), and commits once via `commit_or_raise()` — mirroring
   `ticket_service.checkout_ticket()`'s lock-hold-commit-once pattern for `ticket_type`/`sold_quantity`.
   Still open: the draw job (§8) needs the same guard designed in from the start.

   **Resale-cap race fixed** (`docs/bugs.md` #13): the resale-cap check ran *before* that product
   lock, so two concurrent checkouts by the same fan for the same product both read the pre-race
   count. Checkout only stayed correct because the trigger re-checked after the lock — and the
   trigger itself was racy for any two uncommitted inserts (confirmed: two open transactions each
   inserting 2 units left a fan with 4 of a 3-capped product). Fixed on both layers: the service
   check now runs under the product lock, and `fn_enforce_resale_cap` takes a
   `pg_advisory_xact_lock` on (buyer, product) before summing (migration `d4a7c9e2f1b5`).
   `tests/integration/marketplace/test_resale_cap_concurrency.py` races same-fan checkouts
   (asserting the service's own check rejects the loser), different-fan checkouts (the lock
   doesn't over-serialize), and two raw inserts against the trigger alone; each fails with its
   fix reverted.

   **Regression found and fixed**: the lock above was real but silently ineffective for any
   product in a resale-capped category (`categories.is_resale_capped` defaults `true()` at the DB
   level — category.py:16 — so this was the common case, not an edge case). The resale-cap
   pre-check a few lines earlier (`capped_products = db.query(Product).filter(...).all()`) reads
   the same `Product` rows into the session's identity map *before* the real stock-check query's
   `with_for_update()` runs. Postgres still took the row lock correctly, but SQLAlchemy returned
   the stale pre-lock Python object instead of the freshly-locked row, so `product.quantity <
   item.quantity` ran on stale data. Confirmed directly: racing 3 concurrent checkouts against
   `quantity=1` on a capped category let all 3 "succeed," with final stock landing at `0` rather
   than `-2` — a classic lost update, each thread reading the same stale `quantity=1` and each
   independently writing `0`. Fixed by adding `.populate_existing()` to the `with_for_update()`
   query, which forces SQLAlchemy to overwrite the identity-map copy with the freshly locked row.
   Found and confirmed via the new concurrency tests below, not by inspection — the lock read
   correctly on paper, so this needed real concurrent transactions against a real Postgres to
   surface at all.

   **Verification**: `tests/integration/marketplace/test_orders_concurrency.py` (two tests: an
   oversell guard racing 3 checkouts against 1 unit of stock, and an exact-stock variant racing N
   checkouts against N units to confirm the lock doesn't over-serialize either) and
   `tests/integration/events/test_lottery_concurrency.py` (races 2 concurrent
   `LotteryDrawService.draw_lottery` calls for the same concert, confirming the same
   `with_for_update()` pattern there — item 8 below — actually serializes). Both use a shared
   `tests/integration/_concurrency.py` harness (`threading.Barrier`-synchronized racer threads
   against the real dockerized test Postgres, not mocked). Full suite reconfirmed clean after the
   fix: 393/393 unit, 235/235 integration (232 pre-existing + these 3 new).
2. ~~**The rate limiter's key doesn't include the route**~~ — **FIXED**. `ip_key`/`user_key`
   now fold `request.scope["route"].path` into the Redis key (`rate:ip:<route>:<ip>`), so
   endpoints sharing a `key_func` no longer share one counter.
   ~~**`ip_key` had no `X-Forwarded-For`/`X-Real-IP` handling**~~ — **FIXED**. Behind Render's
   reverse proxy, `request.client.host` was Render's own edge IP for every visitor. Fixed at the
   transport layer with `uvicorn.middleware.proxy_headers.ProxyHeadersMiddleware`
   (`trusted_hosts="*"`, since only Render's network can reach the container directly), not a
   hand-rolled `X-Forwarded-For` parse — that header is client-settable, so a naive parse would
   let an attacker mint a fresh bucket per request. (That fix was itself spoofable and has been
   replaced — see item 49.)
   ~~**Two more real bugs**~~ — **FIXED**: (a) the limiter's `GET` → conditional `SETEX`/`INCR`
   sequence was a non-atomic check-then-act, so a burst of concurrent requests could all see "no
   counter yet" and never trip the limit. Replaced with one `MULTI` transaction (`SET key 0 EX
   window NX` + `INCR`, see the note below). (b) no error handling around the Redis calls — an
   outage 500'd every rate-limited route, including login. Now wrapped in
   `try/except redis.RedisError`, fail-open (lets the request through) rather than fail-closed,
   since availability matters more than enforcement during an outage. Covered by
   `tests/unit/test_rate_limit.py` (a sequential limit test, and a threaded-concurrency test
   firing 50 requests at a `limit=10` bucket). `user_key` still implicitly depends on
   `get_current_user` running first to populate `request.state.user` — an unenforced ordering
   that holds by convention, not a bug in itself.

   ~~**Residual risk: `INCR` then conditional `EXPIRE` were two separate calls**~~ — **FIXED**
   (`docs/bugs.md` #22). A crash, restart or dropped connection between them left a counter with
   no TTL, which only ever grows, so that client got 429 on that route permanently. Now
   `SET key 0 EX window NX` and `INCR` go in one `MULTI`/`EXEC` transaction: the key is always
   created with its TTL, and nothing can run between the two commands. A Lua script would also
   work, but isn't needed: the old version needed Lua only because it branched on `INCR`'s result
   (`if count == 1`), and `SET … NX` moves that condition into Redis, so a fixed command list is
   enough. It also avoids `fakeredis`' extra `lupa` dependency for `EVAL`. Unit test:
   `test_counter_always_has_a_ttl` (checks the TTL is set; the crash window itself can't be
   reproduced in a unit test).
3. ~~`app/db/base.py` didn't import every model~~ — **FIXED**. `Base` now lives in
   `app/db/base_class.py`; `app/db/base.py` is a pure aggregator. See `architecture.md` §5.
4. ~~**Webhook handling isn't idempotent**~~ — **FIXED**, once PayPal was actually integrated
   (§7). `finalize_paypal_payment` only does real work when `payment.status == pending`, so a
   duplicate or out-of-order webhook delivery is a no-op rather than a double-fulfillment — see
   §7 for why no separate event-id ledger was needed.
5. ~~**Minor schema type inconsistencies**: `OrderItem.price` is `Integer` while `Product.price` is
   `Float` (truncates fractional prices in order history); `ShippingAddress.postal_code` is
   `Integer`, which breaks for alphanumeric postal codes (UK, Canada, Japan)~~ — **FIXED**. Two
   migrations (`54347349d0f2`, `bfadb696c92a`): `orders_items.price` → `Float`,
   `shipping_addresses.postal_code` → `String`. Both widen an existing column, so no backfill is
   needed; the matching Pydantic schemas (`OrderItem`, `ManagerOrderItemRead`, `ProductSaleRead`,
   `ShippingBase`) were updated to match so the type fix doesn't get silently undone by
   `response_model=`/request-body coercion at the HTTP boundary.
6. ~~**CORS `allow_origins` is hardcoded**~~ — **FIXED**. `main.py` builds `origins` from a
   `CORS_ORIGINS` setting (comma-separated, default `http://localhost:8080`) — see
   `docs/deployment.md`.
7. ~~**`cart_service.add_to_cart` doesn't lock the `Product` row**~~ — **FIXED**. The stock check
   now runs against a `with_for_update()`-locked row, same as the `Cart`-row lookup beside it.
   Checkout's own lock (item 1) was already the real money-safety gate — `add_to_cart` never
   decrements `product.quantity` — but without this lock a concurrent cart-add could read a
   pre-decrement quantity mid-checkout, a stale-read issue rather than an overselling one.
8. ~~**The draw job needs its own concurrency guard**~~ — **FIXED**; see §8.
9. ~~**Trigger errors have nowhere clean to land.**~~ — **FIXED**. `app/exception/db_triggers.py`
   adds `TriggerViolationError` + 8 typed subclasses, a `translate_trigger_error()` that matches
   a caught `DBAPIError`'s Postgres message against each trigger's known wording, and
   `commit_or_raise()`/`flush_or_raise()` replacing a bare `db.commit()`/`db.flush()` at any write
   a trigger can fire on. Wired into the service functions that reach a trigger-covered
   insert/update and their routers, each catching `TriggerViolationError` and mapping it via
   `e.status_code` (403 for the fan-only-purchase trigger, 400 for the rest). Follows the same
   raise-in-service/catch-in-router shape as `app/exception/checkout.py` — see `architecture.md`
   §2.
10. ~~`products`/`categories` still lack company-scoping~~ — **FIXED for `products`**;
    `categories` never needed it, since every category-mutating endpoint is already
    `require_admin`-only. A product has no `company_id` column, so
    `product_service._resolve_product_company_id()` resolves ownership through whichever of
    `album_details`/`merch_details` references it, then that row's `idol_id`/`group_id`.
    `update_product`, `set_product_image`, and `delete_product` now check this and raise
    `ForbiddenError` for a manager outside their company. A product tied to neither table (plain
    merch) resolves to no owner and stays manager-agnostic — a deliberate state, not a gap.
    `add_product`/`add_bulk_products` stay unscoped, since a bare `Product` has no idol/group link
    yet at creation.
11. ~~**Stale unit/integration tests drifted from production code**~~ — **FIXED**. Several tests
    across `TestProductService`, `TestCategoryService`, `TestCartService`, `TestUserService`, and
    `TestPaymentService` had drifted from already-correct service code — a required parameter
    added under item 10's scoping fix, a schema swapped for the wrong `*Update` class, a mock
    chain that didn't account for a new `with_for_update()` hop, an assertion contradicting the
    documented anti-enumeration behavior (§4 item 18), and a missing required `idempotency_key`
    field (item 16). All were test bugs, not app bugs — every failure was the suite lagging behind
    landed service changes, fixed by updating the tests to match.
12. ~~**Seeded accounts share a hardcoded, publicly-committed password**~~ — **FIXED**.
    `scripts/seed.py` creates an admin, three managers, and twelve fans all with the same password
    — now `SEED_PASSWORD` read from the environment (`os.environ.get("SEED_PASSWORD", ...)`), with
    the old hardcoded string kept only as the local-dev fallback default. `.env.example` documents
    the var (commented out, since it's optional and dev-only). Still on the deployer to actually set
    it before ever running this script against a real database — this fixes the "committed to the
    repo, silently the same everywhere" problem, not the "don't seed a real deployment with
    guessable accounts at all" one, which is a separate judgment call for whoever deploys.
13. ~~**An invalid `category_id` on a product write crashed with a raw 500**~~ — **FIXED**.
    `add_product`/`update_product`/`add_bulk_products` set `category_id` with no existence check,
    so a bad id raised an uncaught `IntegrityError` at commit instead of a 4xx. `update_product`
    now raises `NotFoundError`; `add_bulk_products` checks every referenced category up front,
    all-or-nothing.
14. ~~**Plain "Merch" products have no company ownership at all**~~ — **FIXED**. A manager could
    edit/delete a merch item whose *name* signalled which company it belonged to, with no
    structural link enforcing it — `_resolve_product_company_id` had nothing to resolve merch
    ownership against. Fixed by merging the `Lightstick` category into `Merch` and generalizing
    `lightstick_details` into `merch_details`, rather than building a second near-identical detail
    table — nothing in the business rules ever actually distinguished a lightstick from any other
    piece of official branded merch. Full reasoning: `database-design.md` §3.15/§3.17.
15. ~~**`DELETE /profile/delete` 500'd for any user with a `shipping_addresses` row**~~ —
    **FIXED**. `Users`' relationships to `shipping_addresses`/`cart`/`orders`/`payment` had no
    `passive_deletes`, so SQLAlchemy tried to nullify each child's `user_id` before the parent
    delete — which violated their `NOT NULL` constraints even though the FKs already declare
    `ON DELETE CASCADE` at the DB level. Fixed by adding `passive_deletes=True` to all four, so
    SQLAlchemy lets Postgres's own cascade handle it.
16. ~~**No client-retry idempotency on either checkout endpoint**~~ — **FIXED**.
    `payment.idempotency_key` is a `UUID NOT NULL UNIQUE` column; `PaymentCreate`/
    `TicketCheckoutCreate` both require it, and checkout checks for a matching key before doing
    anything else, raising `DuplicateIdempotencyKeyError` rather than creating a second `Payment`
    row. A double-click or retry now gets a clean rejection instead of a duplicate charge.
17. ~~**`delete_group`/`delete_idol` hard-deleted the row**~~ — **FIXED**. Both are FK targets
    with real cascade behavior — a hard delete would wipe concert-performer history
    (`ondelete="CASCADE"`) or orphan product artist attribution (`ondelete="SET NULL"`). Both
    services now soft-delete via `is_active`, with matching `reactivate_group`/`reactivate_idol`
    endpoints. Store-facing reads filter to `is_active=True`; manager/admin reads and by-id
    lookups don't, so an edit form can still load a deactivated row to reactivate it. Deactivating
    a group doesn't cascade to its idols; a deactivated idol/group is closed to *new* attachments
    (assigning an idol into it, attaching a new release) but existing ones are untouched.
    Reactivation is a dedicated `PATCH .../activate/{id}`, not a field on the general `PUT
    /update`, since neither `Update` schema is a partial body.
18. ~~**Verification/reset tokens had no dev-visible surface**~~ — **FIXED**. `SENDGRID_API_KEY`
    is a placeholder in local dev, so verification/reset emails always failed to send, and the
    token inside had nowhere visible to land since the send happens off the request/response cycle
    (originally a `BackgroundTasks` call, now a Celery task — item 27). `settings.DEBUG=true` now
    prints the full email body — token included — to the console before attempting the real
    SendGrid call. Deliberately not solved by returning the token in the API response:
    `forgot-password` is intentionally anti-enumeration (identical response whether or not the
    email is registered), and a real token in the response would reopen that side channel. `DEBUG`
    must stay `false` in production.

19. ~~**A fan could hold both a direct-sale ticket and an active lottery claim on the same
    concert**~~ — **FIXED**. `lottery_entry_service.apply_to_lottery` didn't check for an existing
    live ticket before letting a fan apply to another tier's lottery — now raises `BadRequestError`
    if one exists. `ticket_service.checkout_ticket` didn't check lottery standing before a direct
    purchase — now raises `LotteryEntryUnresolvedError` if any lottery entry for that concert is
    still `pending` or `won`. The `won`-without-a-live-ticket case (a fan who won but let the
    payment deadline lapse) is the gap `trg_tickets_one_per_concert` alone can't catch. Verified
    with 4 new integration tests against real fixture rows.
20. ~~**`pytest tests` ran integration tests directly against the shared dev database**~~ —
    **FIXED**. See §3 for the full fix. This was the actual root cause of a dozen tests that
    asserted "empty table" behavior only true against a genuinely empty database — one shared bug,
    not a dozen separate ones.
21. ~~**The product-list cache goes stale after every purchase**~~ — **FIXED**. Neither
    `order_service.checkout()` nor `payment_service.finalize_paypal_payment()` invalidated the
    product cache on a successful purchase, despite both decrementing `Product.quantity`. Both now
    call `delete_cached_products()` right after their commit, gated on the same success condition
    that gates the quantity write. `get_cached_products` still hand-rolls a subset of `ProductRead`
    as a raw dict rather than reusing the schema — a schema change won't propagate to the cached
    path; not addressed here. `get_store_page_data` was added to caching in the same pass, built by
    dumping the real `StorePageRead` model instead of a second hand-rolled dict.
    `paginated_product`/`filter_product` stay uncached — `filter_product`'s key space is unbounded
    and client-controlled, so caching it would mean paying for writes that rarely get read back and
    handing an unauthenticated caller a way to fill Redis with junk keys.
22. ~~**Almost no function had a return type, and ~3% of parameters had none**~~ — **FIXED**.
    406 real findings across `app/router` and `app/services`, enforced going forward via ruff's
    `ANN` rules — `tests/*`/`scripts/*` exempted. Sentinel-return functions got precise
    `Literal["forbidden", "not_found"]` unions instead of a loose `str`. Caught two real bugs while
    writing the annotations (a stray-argument `TypeError`, a list-where-instance-expected
    `ValidationError`) and a FastAPI gotcha — a route's own return-type annotation becomes an
    implicit `response_model` when the decorator has none, so a bare ORM class there crashes the
    app at import time; fixed with `response_model=None` where needed. Full reasoning:
    `docs/architecture.md` §5.
23. ~~**Two error-handling conventions coexisted: string sentinels for most RBAC/company-scoping
    failures, real exceptions for checkout/payment and DB-trigger violations**~~ — **FIXED,
    unified on exceptions**. All 14 router+service pairs using the old `_raise_for`/
    `_raise_for_link` sentinel pattern now raise `NotFoundError`/`ForbiddenError`/`BadRequestError`
    (`app/exception/common.py`) — see `docs/architecture.md` §2. Each raise site got a more
    specific message than the single blanket string the old pattern covered every failure reason
    with. `idol_service._validate_refs` and its siblings deliberately keep the sentinel-return
    shape, since a caller needs to inspect/override the result before deciding it's an error.
    Every delete/unassign function in this group now returns the deleted/unlinked ORM object
    itself instead of `Literal[True]`, for callers that want the actual row.
24. ~~**Every `{"msg": "..."}` router return was a bare `dict[str, str]`, invisible to OpenAPI as
    a documented schema**~~ — **FIXED**. Added `app/schema/common.py::MessageResponse` and
    switched every such endpoint (40 across 22 router files) to `response_model=MessageResponse`.
    `/account/login`/`/account/refresh`/`/profile/logout` stay on a raw `JSONResponse` (cookie
    handling, or an extra field alongside `msg`). One real, frontend-visible change:
    `products.py::delete_existing_product` used `{"detail": ...}` instead of `{"msg": ...}` — now
    matches every sibling endpoint, so a client reading `response.detail` there needs to switch to
    `response.msg`.
25. ~~**Four more router functions returned a raw `dict` with no `response_model`**~~ — **FIXED**.
    `cart.py::check_cart`, `products.py::search_existing_product`/`paginated_product`/
    `filter_product` now declare a real `response_model` (`CartDetailRead`, `ProductWithCategoryRead`,
    `ProductsPageRead`). `ProductWithCategoryRead` is a new schema, not a `ProductRead` change —
    `ProductRead.category` is a resolved name (`str`); these three functions return raw `Product`
    rows with the `Category` relationship still attached, so embedding `CategoryRead` directly is
    correct for them. `POST /cart/add_cart` has the same underlying gap (opts out via
    `response_model=None`, returns a raw `Cart` object) but wasn't touched here.
26. ~~**Every remaining service function typed `-> dict[str, Any]` built and returned a plain
    dict, relying on `response_model=` to shape it into a schema at the HTTP boundary**~~ —
    **FIXED**. 21 functions across 7 service files now construct and return the real schema
    instance — every one already had a matching schema and `response_model=` at the router.
    `product_service._build_product_cards` returning `list[ProductCard]` instead of `list[dict]`
    had a ripple effect: callers reading a card by dict key (`get_product_detail`'s recommendation
    logic, `group_service.get_group_detail`'s artist filter) switched to attribute access.
    `ProductCard` intentionally has no `from_attributes` config — it's always hand-constructed from
    already-resolved values, never validated off a raw ORM row. This also surfaced a unit-test
    gotcha: `MagicMock` auto-vivifies any attribute access, which defeats a `from_attributes`
    schema's "missing attribute → use the default" fallback — a mock that never explicitly set
    `debut_date`/`created_at`/etc. passed silently before, then failed validation once the service
    started constructing the real schema. Fixed by making the shared mock factories set every field
    their target schemas need.
27. **Email dispatch moved from `BackgroundTasks` to Celery, and extended past verification-only**.
    `email_verification_process` used to fire via `BackgroundTasks.add_task` — fine for a
    request-scoped flow, but `lottery_draw_service.draw_lottery` is itself a Celery task with no
    request to hang a `BackgroundTasks` off of, so its win/loss/payment-reminder notifications
    never had a matching email. Every email send (verification, order placed, ticket confirmed,
    lottery win, lottery loss, lottery ticket payment confirmed) now goes through one
    `app.tasks.email.send_email` Celery task, dispatched via `celery_app.send_task(...)` at each
    call site. Subject/body text moved out of inline f-strings into
    `app/utils/email_templates.py`'s `EmailTemplate` enum, one member per email, with `.subject`
    and `.render(**fields)`. Caught two real bugs while wiring this up: the task function in
    `app/tasks/email.py` was named the same as the `send_email` helper it called, so it shadowed
    its own import and recursed into itself instead of ever sending anything; and
    `app/celery_app.py`'s `include` list never listed the new `app.tasks.email` module, so a worker
    would never discover the task at all.
28. **Extended Redis caching past the product list to every other unauthenticated, unpersonalized
    page-shaped read**: `GET /concerts/events-page`, `GET /idols/members-page`,
    `GET /groups/groups-page`, `GET /venues/all`, `GET /idol_colors/all`. Same shape as the
    existing product cache (`app/cache/cache_service.py`): msgpack-serialized, 5-minute TTL
    (`_TTL_SECONDS`), invalidated on every add/update/delete/reactivate that can change the cached
    page, called from the router right after the mutating service call succeeds — not from inside
    the service, since `cache_service.py` already imports these services for the read side, and a
    service importing back would be a circular import. `groups-page`'s `member_count` and
    `members-page`'s active-groups filter each depend on the *other* domain's rows, so an idol
    add/update/delete/reactivate invalidates both caches, and so does a group
    add/update/delete/reactivate. Venue/idol-color edits do **not** invalidate `events-page`'s
    embedded `VenueRead`/an idol's embedded color hex — accepted staleness (up to 5 minutes) on
    cosmetic, non-money fields, same trade-off the product cache already made and documented in
    item 21, not chased further here.
29. **Extended the same caching to every manager/admin settings page**: `GET
    /idols/manager-idols-page`, `GET /idols/manager-idol-form-page`, `GET
    /groups/manager-groups-page`, `GET /concerts/manager-events-page`, `GET
    /products/manager-products-page`, `GET /products/manager-product-form-page`, `GET
    /management_companies/all`. Same TTL+invalidate-on-write shape as item 28; these never 404 on
    an empty result (a brand-new company's empty product list is a normal state), so there's no
    `None` branch to cache around, unlike the store-facing pages. The two products pages
    are the only ones keyed by `company_id` (`products:manager_products_page:<company_id|"all">`)
    since they're the only ones scoped — a manager's cached page must never leak into another
    company's, or into the admin's unfiltered view. Their `company_id` isn't a column on `Product`
    itself (resolved indirectly through `album_details`/`merch_details`), so invalidation clears
    every company's key via `redis_client.keys(...)` rather than computing which one a given write
    actually touched — an O(N) scan, fine at this project's key count, not something a
    high-traffic deployment would want unchanged. Idol/group/idol-color mutations cross-invalidate
    into whichever manager pages embed their rows (the idol/group form dropdowns, the color
    picker), same reasoning as item 28's members/groups cross-invalidation. None of these GET
    endpoints checked auth at the time; the six `manager-*-page` ones now do (item 48).
    `/management_companies/all` stays public by design (company names only, for pickers,
    `api-spec.md`).
30. ~~**`POST /order/checkout` emailed "your order has been placed" even on a declined mock
    payment**~~ — **FIXED**. `OrderService.checkout` correctly gates the in-app
    `order_confirmation` notification on `payment.status == PaymentStatus.success`, but the
    router's `EmailTemplate.ORDER_PLACED` dispatch had no such gate — it fired on any non-exception
    return, and a decline (`simulate_succ=false`) doesn't raise, it just sets `order.status =
    cancelled` and returns normally. Found while writing up the checkout flow for the monolith
    README; fixed by skipping the email when `order.status == OrderStatus.cancelled`. The
    equivalent ticket path (`ticket_service.checkout_ticket`) never had this bug — its email
    dispatch already lives inside the same `if payment.status == PaymentStatus.success:` block as
    the notification, in the service rather than the router.
31. **Extended the same caching to the idol/group detail pages**: `GET /idols/{id}/detail`,
    `GET /groups/{id}/detail`. Same TTL+invalidate-on-write shape as items 28/29, but per-id keyed
    (`idols:detail:<id>`, `groups:detail:<id>`) rather than one shared key, since each id is its own
    cache entry. An idol's detail page embeds its group and its siblings (other idols sharing its
    `group_id`); a group's detail page embeds every member's idol data — so a write to either side
    can invalidate detail pages keyed by ids the write has no direct handle on (renaming a group
    must bust the cache of idols the update endpoint never sees an id for). Rather than resolve
    which ids share a `group_id` before every write, `CacheService.delete_cached_idol_details`/
    `CacheService.delete_cached_group_details` each clear their whole namespace via
    `redis_client.keys(...)`, same O(N)-scan tradeoff as item 29's manager-products invalidation —
    called together from every idol and group mutation (add/update/delete/reactivate/image-upload),
    since either side's write can affect both caches.
32. **Converted `cache_service.py` from a flat module of functions to `class CacheService` (all
    `@staticmethod`s)**, matching the router/service-layer convention documented in
    `architecture.md` §2 item 2 — every caller across 9 files now imports `CacheService` and calls
    `CacheService.get_cached_x(...)`/`CacheService.delete_cached_x(...)` instead of importing each
    function by name. While sweeping for leftover direct `redis_client` calls outside
    `cache_service.py`, found two in `products.py` (`add_new_product`, `add_new_product_with_detail`)
    that called `redis_client.delete("products:list")` directly instead of going through
    `CacheService.delete_cached_products()` — which also clears `products:store_page`. Both spots
    only cleared the `/products/all` cache, so a product added through either endpoint left the
    store page's cached product list stale for up to 5 minutes; now fixed as a side effect of
    routing both through `CacheService`. `rate_limit.py`'s direct Redis calls (now a
    `SET NX` + `INCR` transaction, then `ttl`) were deliberately left alone — fixed-window rate limiting is a different concern from
    page caching and has no `CacheService` equivalent to route through.
33. **Cached `GET /products/{id}/detail` and `GET /concerts/{id}/detail`**, both reported by the
    frontend as hot paths (`ProductDetailPage.vue`/`EventDetailPage.vue`). The product one is a
    straight extension of item 31's shape: `products:<id>:detail`, invalidated (namespace-wide,
    same fan-out reasoning as idol/group details — recommendations pull from every other product)
    from every product mutation endpoint.

    The concert one is not that simple: `ConcertDetailRead` bundles `has_ticket`/
    `has_won_lottery`/`entered_campaign_ids`/`my_lottery_preferences` alongside the public
    concert/venue/ticket-types/lineup/campaigns data, and those four fields are per-viewer —
    caching the response verbatim would let one fan's cache hit leak another fan's ticket/lottery
    state. Fixed by splitting `concert_service.get_concert_detail` (removed) into
    `get_concert_detail_public` (concert/venue/ticket_types/lineup/performing_groups/campaigns
    only, personalized fields left at their False/empty schema defaults — this is the part
    `CacheService.get_cached_concert_detail` caches under `concerts:<id>:detail`) and
    `get_personalization` (the four per-viewer fields, computed fresh on every request, never
    cached). `get_concert_detail_by_id` merges them with `result.model_copy(update=...)` only
    when a fan is logged in; a guest gets the cached bundle as-is. Chosen over the simpler
    alternative (skip the cache entirely for logged-in fans) because it keeps the cache-hit rate
    for logged-in traffic too, at the cost of one small uncached query per request for ticket/
    lottery state — same shape as `get_cached_store_page`.

    Unlike the idol/group namespace-wide invalidation, every write that can change a concert's
    cached bundle (the concert itself, one of its ticket types, a lottery/direct-sale campaign,
    a performer credit) already knows its own `concert_id` (or can resolve it via
    `TicketTypeService.get_ticket_type` for campaigns, which only have `ticket_type_id`), so
    `CacheService.delete_cached_concert_detail(concert_id)` is a precise single-key delete wired
    into `concert.py` (update/cancel/assign-performer/unassign-performer),
    `ticket_type.py` (add/update/delete), `lottery_campaign.py`, and `direct_sale_campaign.py`
    (add/update/delete on both).

    **Known, accepted gap, not fixed here**: `TicketType.sold_quantity` and a lottery campaign's
    `entry_count`/`status` change during ticket purchase (`ticket_service`, `payment_service`) and
    lottery draw (`lottery_draw_service`, run async in a Celery worker) — neither invalidates this
    cache, so a concert's displayed availability/entry-count can lag up to 5 minutes after a
    purchase or draw. Deliberately not chased into those flows here: unlike item 21's product-cache
    bug, this never risks overselling (the actual capacity check in `ticket_service`/
    `payment_service` reads live DB state, not the cache) — it's a display-only staleness, same
    category as item 28's accepted venue/idol-color staleness, just flagged explicitly since it
    touches ticket availability rather than a cosmetic field.
34. **Integration coverage pass**, run against a real Postgres+Redis (the pre-existing local
    `i-dolly-backend` Docker Compose project's `postgres`/`redis` containers, driven via the
    already-built `i-dolly-backend-app` image rather than a fresh env — every test in this item was
    actually executed, not just statically verified, which is the first time that's been possible
    for integration tests in a session without a live DB otherwise reachable, per §3). Added
    `tests/integration/identity/test_profile.py` (`/profile/me`, `/change-password`,
    `/forgot-password`, `/set-password`, `/logout`, `/make-admin`, `/create-manager`) and
    `test_account.py` (`/account/refresh`, `/verify-request`, `/verify`);
    `tests/integration/events/test_venues.py` (full `/venues` CRUD); `tests/integration/shared/
    test_notifications.py` (all four `/notifications/*` endpoints, seeded with a direct
    `type="password_reset"` row — the one notification type needing no order/ticket/lottery_entry/
    concert FK); `tests/integration/marketplace/test_payment.py` (`/payment/status/*`, plus
    `/payment/paypal/capture` and `/payment/paypal/webhook` with `create_order`/`capture_order`/
    `verify_webhook_signature` mocked — no real PayPal sandbox call). Extended
    `tests/integration/test_permissions.py` (reusing its existing `Factory`) with
    `/lottery_preferences/*`, `/lottery_entries/*` beyond `/apply`, and `/tickets/*` beyond
    `/checkout`.

    **Found and fixed along the way**: `UserService.promote_admin` (backing `/profile/make-admin`)
    only ever set the deprecated `is_admin` column, never `role` — but `require_admin` checks
    `role`, which `database-design.md`/`architecture.md` already document as the actual source of
    truth. So promoting a user through the only endpoint that does it left them just as unable to
    reach admin routes as before. Now sets both (still sets `is_admin` too, since that column isn't
    dropped yet). Caught by a regression test in `test_profile.py`
    (`test_make_admin_promotes_role_not_just_the_deprecated_flag`) that asserts the promoted user's
    *existing* access token gains admin access immediately, since `role` is read fresh from the DB
    per request rather than baked into the token. The two unit tests that exercised the old
    `is_admin`-only check (`test_user_service.py`) were updated to match.

    **Not covered here, still open**: group/idol CRUD *success* paths as an actual authenticated
    manager/admin (`test_permissions.py`'s `Factory` has no `group()` builder, and every existing
    group/idol test — in the domain-split `test_main` files — only reaches the 401/403/404 RBAC
    boundary, never a real 200). `/payment/status/order/{id}`'s found-case (needs a full
    product/cart/shipping-address chain behind a real `/order/checkout`, not built here — only its
    401/404 paths are covered). See §5 for both.
35. **`Object | Literal[False]` → `Object | None` across every plain-read service method**
    (~60 methods, 23 service files plus `cache_service.py`). `None` is Python's actual "nothing
    here" value and what `db.get(...)`/`.first()` already return on a miss, so a read wrapping one
    of those no longer needs a second falsy value meaning the same thing — see the updated
    convention note in `architecture.md` §2. Multi-value sentinels that happen to include `False`
    alongside other string outcomes (`product_service.update_product`'s
    `Literal[False, "forbidden", "price_locked", "category_not_found"]` and similar) were left
    alone on purpose — that's a different, still-valid pattern (`architecture.md` §2's "private
    multi-value helper" case), not the one this item touched. Every caller checking `if not
    result:` needed no change (`None` and `False` are both falsy); routers/tests using `is False`
    explicitly were updated to `is None`.

    **Found two real collisions along the way** — cases where `False` and `None` had already been
    doing two *different* jobs in the same function, which the rename would have silently merged
    into one, losing information callers relied on:
    - `OrderService.cancel_placed_order` returned `None` for "order not found" and `False` for
      "found, but already shipped" — `order.py`'s router turned these into 404 vs 400
      respectively. Fixed by raising `BadRequestError` for the "already shipped" case instead of
      returning a second falsy value, matching the exception-hierarchy convention item 199 of
      `architecture.md` already documents for this; the router now catches `ServiceError` for that
      endpoint.
    - `CartService.add_to_cart` returned `None` for "insufficient stock / product not found" and
      `False` for "user not found" (not reachable in practice — `user_id` always comes from an
      already-validated `get_current_user`, but the router still branched on it). Same fix:
      `NotFoundError` instead of a second falsy value.

    Neither collision was caught by a test — nothing exercised the "already shipped" 400 path or
    the (practically unreachable) "user not found" path, so a mechanical rename would have quietly
    turned both `HTTPException` branches into dead code without a single red test. Found instead by
    reading each router's own `is False`/`is None` branches during review, before running anything.
    Confirmed clean afterward: 393/393 unit, 232/232 integration (the latter against the real
    Postgres/Redis stack per item 34).

36. **Hardcoded value-set strings → `class X(str, Enum)` across identity/events/shared, matching
    the pattern `OrderStatus`/`PaymentStatus`/`ShippingStatus` already used in marketplace.** Before
    this, only marketplace had real Python enum classes backing its status columns; every other
    domain used a bare SQLAlchemy `Enum("a", "b", "c", name=...)` with no Python-side type, and
    service code compared against raw string literals scattered across call sites (`current_user.
    role == "manager"`, `ticket.status = "paid"`, `NotificationService.create_notification(db,
    user_id, "order_confirmation", ...)`, etc.) — a typo in any of them would have been a silent
    no-op or an `IntegrityError` at commit, not a caught-at-the-boundary validation error. New
    classes, one per model column, each living in the schema file that already owns that field's
    Read/Update model (see `architecture.md` §2): `UserRole` (`schema/identity/user.py`),
    `TicketTier`/`SaleMethod` (`schema/events/ticket_type.py`), `ConcertStatus`
    (`schema/events/concert.py`), `CampaignStatus` (`schema/events/lottery_campaign.py`),
    `DirectSaleCampaignStatus` (`schema/events/direct_sale_campaign.py`), `LotteryEntryStatus`
    (`schema/events/lottery_entry.py`), `TicketStatus` (`schema/events/ticket.py`),
    `NotificationStatus`/`NotificationType` (`schema/shared/notification.py`), and `ReleaseFormat`
    (`schema/marketplace/album_detail.py`). Every model `Column` now wires the matching class in
    (`Column(Enum(TicketStatus, name="ticket_status_enum"))`) instead of a bare inline value list;
    `server_default=` stays the plain string label since that's DDL text, not a Python default —
    no migration needed, the underlying Postgres enum types and labels are unchanged. Every
    comparison and assignment across the touched service/router files (~30 files: every
    `_manager_scope_violation` helper, `require_admin`/`require_manager_or_admin`, checkout/payment/
    lottery-draw status transitions, every `NotificationService.create_notification(...,
    notification_type=...)` call site) now uses the enum member instead of a raw string. Deliberately
    left alone: the sentinel-return strings the previous item's note already carves out (`Literal[
    "forbidden", "not_found"]` and similar multi-way function results — not a model column's value
    set) and every test file, since `str, Enum` members compare equal to plain strings and existing
    tests already mix literal strings with enum members for the fields that already had them
    (`OrderStatus`/`PaymentStatus`) — extending this to ~280 test-file occurrences across 22 files
    would have been pure churn with no behavior change. Confirmed clean: 393/393 unit, 232/232
    integration (real Postgres/Redis stack per item 34).

37. **Closed the remaining gap item 23 left open: six service methods that still returned a
    `Literal["forbidden", "not_found", ...]` sentinel instead of raising, because they didn't go
    through the old `_raise_for`/`_raise_for_link` router helper item 23's sweep was scoped to.**
    Converted to the same `NotFoundError`/`ForbiddenError`/`BadRequestError` hierarchy as everywhere
    else: `UserService.create_manager_user`, `ProductService.add_product_with_detail`/
    `update_product`/`set_product_image`/`delete_product`/`get_product_sales_page`, and
    `LotteryDrawService.draw_lottery` (called from `app/tasks/lottery.py`'s Celery task, not a
    router — an uncaught `ServiceError` there just fails the task, which is strictly more
    informative than the string sentinel nothing was reading before, since `PUT
    /concerts/lottery-draw/{id}` is fire-and-forget and never inspected the task's return value).
    `draw_lottery`'s return type was `-> dict` even though every early-return was a bare string
    that didn't match `dict` either — now `-> LotteryResult`, built as a real
    `LotteryResult(...)` instance on success instead of an untyped dict literal. Every router
    caller now does the one-line `except ServiceError as e: raise HTTPException(status_code=e.
    status_code, detail=str(e)) from e` instead of a chain of `if result == "...":` checks.
    One deliberate status-code change: `add_product_with_detail`'s `category_not_found`/
    `owner_not_found` (a bad FK reference in the POST body) moved from 400 to 404, matching how
    every other "referenced row doesn't exist" case in this codebase is already handled
    (`concert_service.add_concert`, `lottery_campaign_service.add_campaign`, etc. all raise
    `NotFoundError` for exactly this shape) — nothing tested the old 400, so this was a real
    inconsistency being fixed, not a documented contract being broken; `artist_inactive` stayed
    `BadRequestError`/400 (a state issue, not a missing reference) and `forbidden`/`price_locked`
    stayed `ForbiddenError`/403, both unchanged from before.

    Deliberately NOT touched: `idol_service._validate_refs` — still sentinel-returning, and still
    should be. It's a private helper whose callers (`add_idol`/`update_idol`) need to inspect and
    sometimes override its result (`update_idol` treats `"group_inactive"` as a non-error when the
    idol was already in that group before it got deactivated) before deciding it's an error, which
    an immediately-`raise`d exception can't express — `docs/architecture.md` §2 already documents
    this as the one legitimate exception to the "raise, don't return a sentinel" rule, not an
    oversight. Its sentinel values themselves were still a bare `Literal["company_not_found", ...]`
    though, so as a follow-up they're now a local `class _RefIssue(str, Enum)` next to the helper
    in `idol_service.py` — not `app/schema/`, since this isn't a model column's value set, just a
    private helper's own multi-way result compared against in two places (`add_idol`/`update_idol`).
    Same motivation as item 36's enum sweep (a typo in a member name is a caught `AttributeError`,
    not a string that silently never matches an `if error == "...":` branch) applied to the one
    sentinel-returning case item 36 didn't reach because it wasn't a `Column`. No behavior change —
    confirmed via the existing `add_idol`/`update_idol` tests, which already asserted on the public
    `NotFoundError`/`BadRequestError` raised around this helper, not on its internal return value:
    393/393 unit, 232/232 integration (real Postgres/Redis stack per item 34).

38. **Simplified ~33 genuine read methods that re-checked a result already known to be falsy or
    non-`None`, adding a branch that could never behave differently from just returning the query.**
    Two shapes:
    - A bare `list[X]`-returning read (`result = db.query(X)...all(); if not result: return None;
      return result`) collapsed to `return db.query(X)...all()`, typed `-> list[X]:` instead of
      `list[X] | None`. `.all()` already returns `[]`, never `None`, and `[]` is exactly as falsy as
      `None` was to the router's existing `if not result: raise HTTPException(404, ...)` — so this
      is a pure simplification, not a behavior change, for every router except one (below).
    - A single-object read that was only `db_x = db.get(X, id); if not db_x: return None; return
      db_x` (no other logic in between) collapsed to `return db.get(X, id)` directly. Stays typed
      `X | None` — unlike the list case, `.get()`/`.first()` genuinely can return `None`.
    26 files: `concert_service` (`get_concerts`/`get_performers`/`get_all_performers`),
    `idol_service.get_idols`, `group_service.get_groups`, `venue_service.get_venues`,
    `ticket_type_service.get_ticket_types`, `lottery_campaign_service.get_campaigns`,
    `direct_sale_campaign_service.get_campaigns`, `lottery_entry_service`
    (`get_my_entries`/`get_entries_for_campaign` — kept their existing `NotFoundError`/
    `ForbiddenError` pre-checks, only the final list return was simplified),
    `lottery_preference_service.get_my_preferences`, `management_company_service.get_companies`,
    `position_service` (`get_positions`/`get_idol_positions`/`get_all_idol_positions`),
    `idol_color_service.get_idol_colors`, `merch_detail_service.get_merch_details`,
    `album_detail_service.get_album_details`, `genre_service`
    (`get_genres`/`get_album_genres`/`get_all_album_genres`), `category_service.get_categories`,
    `product_service.list_of_products`, `payment_service`
    (`fetch_payment_status`/`fetch_ticket_payment_status`/`fetch_all_payments`),
    `order_service.fetch_single_placed_order` (and `get_user_shipping_status`, rewritten as a
    one-line ternary since it projects `.shippingstatus` off the queried row rather than returning
    the row itself), `shipping_service` (`fetch_address`/`get_address_by_id`),
    `notification_service.get_my_notifications`, `ticket_service.get_my_tickets`.

    **Deliberately NOT touched**: any read that wraps its query result in a bigger Pydantic object
    before returning (`get_events_page`, `get_members_page`, `get_group_detail`, `get_idol_detail`,
    `get_groups_page`, `get_concert_detail_public`, `get_store_page`, `get_product_detail`,
    `cart_service.see_cart`, `product_service.search_product`). A Pydantic model instance has no
    `__bool__`/`__len__` and is always truthy, so `if not entity: return None` in front of building
    one is the *only* way the router can tell "nothing here" from "found" — collapsing that check
    away would silently turn every empty result into a 200 with a half-built page instead of a 404.
    Same reasoning for `authenticate_user`/`verify_refresh_token` (real validation logic between the
    query and the return, not a redundant re-check) and the private helpers `idol_service.
    _validate_refs`/`ticket_service._existing_live_ticket`/`_unresolved_lottery_entry`.

    **Found one real bug while auditing router callers for the list-shape change**:
    `router/marketplace/payment.py::check_payment_status_all` checked `if payment is None:` against
    `fetch_all_payments`'s result — correct against the old `list[Payment] | None`, but silently
    wrong against the new `list[Payment]` (an empty list is never `None`, so a user with zero
    payments would have gotten a 200 with `[]` instead of the intended 404). Fixed to `if not
    payment:`, matching every sibling router's own check. Every other caller (routers and
    `CacheService`'s own wrappers around `list_of_products`/`get_venues`/`get_idol_colors`/
    `get_companies`) already used a falsy check, not an `is None` check, so needed no change.

    Test fallout: every `test_*_empty` unit test for a converted list-returning method asserted
    `result is None`; all ~27 switched to `result == []` (behavior at the HTTP boundary is
    identical — `[]` and `None` are both still falsy to the router's `if not result:`). Confirmed
    clean: 393/393 unit, 232/232 integration (real Postgres/Redis stack per item 34).

    Every test asserting the old sentinel value (`test_lottery_draw_service.py` ×6,
    `test_product_service.py` ×4, `test_user_service.py` ×3) switched to `pytest.raises(...)`.
    Confirmed clean: 393/393 unit, 232/232 integration (real Postgres/Redis stack per item 34).

40. ~~**Unit tests were sending real emails through SendGrid**~~ — **FIXED**. Two compounding bugs:
    - `app/utils/email_sender.py::send_email` only used `settings.DEBUG` to print a dev banner —
      it still called the real SendGrid API afterward regardless, on the assumption that a local
      `SENDGRID_API_KEY` is always a placeholder so the real send just fails harmlessly. That
      assumption doesn't hold once a real key is configured locally (e.g. to test the email flow
      end to end), which is exactly this project's actual local setup: `DEBUG=true` *and* a real
      key. Fixed by `return`ing right after the dev-banner print instead of falling through.
    - `tests/unit/events/test_lottery_draw_service.py`'s win/loss tests never mocked
      `celery_app.send_task` (unlike `test_user_service.py`/`test_auth_service.py`, which already
      did), so every winner/loser `draw_lottery` produces enqueues a real `LOTTERY_WON`/
      `LOTTERY_LOST` email task — which, with a real worker consuming the same Redis broker and
      the `send_email` bug above, gets actually delivered. Fixed at the root rather than patching
      that one file: a new autouse fixture in `tests/unit/conftest.py` mocks
      `app.celery_app.celery_app.send_task` for every unit test, so no test — this one or a future
      one — can reach a real Celery dispatch regardless of whether it remembers to mock it itself.
      Same defense-in-depth reasoning as `tests/conftest.py`'s existing `fake_redis` patch.

    Verified by temporarily poisoning `sendgrid.SendGridAPIClient.send` to raise if ever called
    and running the full unit suite — 393/393 passed, confirming nothing reaches it. `docs/`
    doesn't have a way to verify the second fix (`send_email`'s DEBUG short-circuit) against a live
    SendGrid account from here; reasoned safe instead, since no test exercises `email_sender.py`
    directly and the change only ever short-circuits a branch that previously either silently
    failed (placeholder key) or shouldn't have run at all (real key, which was the actual bug).

41. ~~**Migrated transactional email from SendGrid to Resend**~~ — **FIXED**. `app/utils/email_sender.py`
    now calls `resend.Emails.send(...)` instead of `SendGridAPIClient.send(...)`; same `send_email(to_email,
    subject, body)` signature, same `settings.DEBUG` dev short-circuit (item 40). `Settings.SENDGRID_API_KEY`
    is gone, replaced by `RESEND_API_KEY`; `FROM_EMAIL` is unchanged but now must be on a
    Resend-verified domain (or the sandbox `onboarding@resend.dev`) rather than an arbitrary address.
    `requirements.txt`, `.env.example`, CI (`.github/workflows/test.yml`'s two `SENDGRID_API_KEY`
    secret refs), and `render.yaml` all updated to match.

    While updating `render.yaml`, found a pre-existing gap unrelated to this migration: the
    `i-dolly-backend-worker` service's `envVars` never included `SENDGRID_API_KEY`/`FROM_EMAIL` at
    all (only the web service had them), even though the worker is the process that actually runs
    `app.tasks.email.send_email` and `Settings` has no default for that key — so the worker
    container should have failed to boot on Render whenever it was last (re)deployed from this
    config. Added `RESEND_API_KEY`/`FROM_EMAIL`/`DEBUG` to the worker's `envVars` as part of this
    change; worth confirming on the next real Render deploy that the worker was actually getting
    these some other way (e.g. set by hand in the dashboard, out of sync with this exported file).

    Verification: `py_compile` + `ruff check --select F401,F811,F821` clean; full unit suite
    (393/393) unaffected, since the autouse `celery_app.send_task` mock from item 40 stops any
    test from reaching `email_sender.py` at all. No live Resend account available from here to
    smoke-test an actual delivery — same caveat as item 40's SendGrid verification.

    **Follow-up**: bought `i-dolly-app.site` (Cloudflare Registrar) and verified `mail.i-dolly-app.site`
    as a Resend sending domain — DKIM (TXT), two SPF-related CNAMEs (`rsend.mail`/`send.mail`
    pointing at Resend's `forge.rmta.net` infrastructure), and a DMARC TXT (`_dmarc`, `p=none`), all
    added via Cloudflare DNS with the two CNAMEs set to "DNS only" (a proxied/orange-cloud CNAME
    would have broken verification, since Cloudflare's proxy only speaks HTTP(S)). `.env`'s
    `FROM_EMAIL` updated to `noreply@mail.i-dolly-app.site` — also fixes a bad prior value
    (`i-dolly-backend.onrender.com`, a bare hostname with no `@`, not a valid email address at all).
    With the domain verified, sends are no longer sandbox-restricted to the Resend account owner's
    own inbox — this closes out the "no live account to test against" caveat above for local/manual
    testing, though CI and the deployed Render services still only have a placeholder/unset key
    unless `RESEND_API_KEY`/`FROM_EMAIL` are updated there too (`render.yaml`'s `sync: false` means
    Render's dashboard, not this file, holds the real values).

42. ~~**Email bodies were plain text sent under Resend's `html` param**~~ — **FIXED**.
    `app/utils/email_sender.py`'s `resend.Emails.send(...)` call has always passed `body` as the
    `html` field (true since the SendGrid→Resend migration in item 41), but every
    `EmailTemplate` body in `app/utils/email_templates.py` was plain text with `\n\n` separators —
    HTML collapses bare newlines to spaces, so every email would have rendered as one run-on
    paragraph with no line breaks, and the verification/reset links would have shown as bare
    unclickable URL text instead of a link. Converted all seven templates
    (`EMAIL_VERIFICATION`, `ORDER_PLACED`, `TICKET_CONFIRMED`, `LOTTERY_WON`, `LOTTERY_LOST`,
    `LOTTERY_PAYMENT_CONFIRMED`, `RESET_PASSWORD`) to real HTML: `<p>` per paragraph, `<br>` for
    same-paragraph line breaks, `<a href="{link}">` for the verification/reset links. Every
    interpolated field is either an `EmailStr` validated at the schema boundary (`{email}`) or a
    server-generated value (ids, prices, an HMAC-signed `{link}` token) — none are arbitrary user
    text, so no HTML-escaping was needed on the placeholders themselves.

    Verification: `py_compile` + `ruff check --select F401,F811,F821` clean; full unit suite
    (393/393) — the one test that inspects email body content
    (`test_user_service.py::test_reset_password_process`) only asserts the link substring is
    present, which still holds verbatim inside the new `<a href="...">` markup.

43. ~~**`orders.shippingstatus` was never populated**~~ — **WRONG PREMISE, corrected; the real
    bug was the opposite (duplicate rows) — FIXED**. This item originally claimed nothing ever
    inserted a `shipping_status` row, based on a grep for `ShippingStatus(`. That grep missed
    `payment_service.py`, which imports the model as `ModelShipStatus` and has always inserted one
    in `PaymentService.create_payment` (every checkout, status set by the payment outcome) — and
    `finalize_paypal_payment` inserted *another* on PayPal capture. The "fix" here (a third insert
    in `OrderService.checkout()`) made every order carry 2–3 rows. With `Order.shippingstatus`
    `uselist=False` and no unique constraint, which row loaded was arbitrary — a declined mock
    order carried both `pending` and `cancelled`, so `ship_order` could ship an unpaid order
    (`docs/bugs.md` #1).

    Real fix: `create_payment` is the single creator of the row; the extra insert in `checkout()`
    was removed; `finalize_paypal_payment` now updates the existing row (status + `updated_at`)
    instead of inserting. Backstopped by migration `a9d3f5b7c1e2`, which adds
    `uq_shipping_status_order_id` (no dedupe step — no orders were created while the duplicate-row
    code was live). Regression
    unit test: `test_order_finalize_updates_existing_shipping_status_not_insert`. Verified live
    (2026-09-25): the integration suite's `alembic upgrade head` from empty reached `a9d3f5b7c1e2`,
    `uq_shipping_status_order_id` exists, and all 235 integration tests passed.

    Also added `ShippingStatusResponse.updated_at` (was `status`-only) so an order-detail page can
    show *when* it shipped, not just that it did — this exposed a second, smaller issue:
    `shipping_status.updated_at`'s `server_onupdate=func.now()` documents intent to SQLAlchemy but
    isn't backed by an actual Postgres trigger, so it would never have actually updated on a status
    change. Both `OrderService.update_shipping_status()` (the pre-existing admin free-form override)
    and the new `ship_order()` now set `updated_at` explicitly rather than relying on that.

    Verification: `py_compile` clean; full unit suite (404/404); `ship_order`'s control flow
    (cross-company manager rejected, same-company manager succeeds + notifies, already-shipped
    order rejected) exercised with a mocked session, since Docker was unavailable this session for
    the usual throwaway-Postgres pass — worth a real live-DB run of a full checkout →
    single_placed_order round trip once Docker's back, to confirm end to end rather than at the
    schema/mock layer alone.

44. ~~**Transactional emails showed prices in dollars, and ticket emails showed the pre-tax
    price**~~ — **FIXED**. `ORDER_PLACED`, `TICKET_CONFIRMED` and `LOTTERY_PAYMENT_CONFIRMED`
    formatted amounts as `${x:.2f}`, but every price is whole yen and PayPal orders are created in
    `JPY`. They now render `¥{x:,.0f} (tax included)`. The two ticket emails also passed
    `ticket_type.price` (stored tax-exclusive) while the fan is charged `with_tax(price)`; they now
    pass the checked `total_amount`, so the email matches the charge. `ORDER_PLACED` already used
    the tax-inclusive `order.total_price`. Separately, its bare `Status: {status}` line (the raw
    `OrderStatus`, easily misread as shipping status) is now `Payment: Paid` / `Payment: Awaiting
    payment confirmation` (PayPal, not yet captured). Still open: no follow-up email is sent when
    `finalize_paypal_payment` captures a PayPal payment, for orders or tickets.

    Verification: all three templates rendered with int/float/`Decimal` amounts; unit suite
    444/444. No real email was sent.
45. **Rate-limit tuning pass**, prompted by benchmarking `GET /products/store-page` and finding its
    `5, 60` budget (per-IP) exhausted almost immediately under any real browsing pattern, not just
    an attacker's. Audited every `rate_limit(limit, window, key_func)` call across `app/router`
    and grouped them by what each is actually defending: money/inventory mutations (checkout, cart,
    lottery entry — `3/60`) and auth-abuse surfaces (register, login, forgot-password — `3-10/60`)
    were already correctly tight and left untouched; several self-scoped or public-cached reads
    were sharing that same tight budget with no abuse rationale behind it, just a copy-pasted
    number. Bumped: `GET /products/all`/`GET /products/store-page` `5→30` (cache-backed, 5-min TTL,
    the DB is already protected — this budget was guarding against scraping, not load, and 5/min
    is below normal SPA browsing traffic on one shared IP); `GET /profile/me` `10→60` (fired on
    every SPA navigation/bootstrap); `GET /payment/status*` (all, order, ticket) `5→20` (polled
    during PayPal's async capture flow, §7 — 429ing mid-checkout is the worst place for this to
    bite); `GET /order/single_placed_order/{id}` `3→15` (a plain read that was sitting at the same
    budget as `checkout_order`'s actual mutation, above it in the same file — looked copy-pasted
    rather than deliberate); `GET /notifications/unread-count` `30→60` (explicitly documented as
    polled, `notification.py`'s own comment says "well above" the poll rate — widened the margin);
    `GET /shipping_addresses/fetch` `5→20` (hit during checkout's address-selection step).

    **Separate bug, not a tuning issue**: `GET /shipping_addresses/fetch_byid/{address_id}` was
    keyed on `ip_key`, the only shipping endpoint not using `user_key` — everyone behind the same
    IP shared one bucket for arbitrary users' address-by-id lookups, and a user switching networks
    reset their own. Fixed to `user_key` to match every sibling endpoint on this resource; limit
    left at `5/60` since only the key was wrong, not the number. **This broke the route**: unlike its
    siblings it has no `get_current_user` dependency, so `user_key` finds no user and every request
    500s — open as `docs/bugs.md` #28.

    **Gap found while benchmarking, also fixed here**: `GET /products/{id}/detail`, `GET
    /groups/{id}/detail`, and `GET /idols/{id}/detail` had no `rate_limit` dependency at all,
    unlike their sibling cache-backed reads (`/products/all`, `/products/store-page`,
    `/groups/all`, `/idols/all`, all `10-30/60, ip_key`) on the same pattern (item 31/33's per-id
    detail caches). Added `rate_limit(30, 60, ip_key)` to all three, matching the budget already
    used for `/products/all`/`/products/store-page` — a per-id detail page is browsed at least as
    often as a list page, so no reason for a tighter number here.

    **`GET /concerts/{id}/detail`** had the same missing-limiter gap, but couldn't take the flat
    `ip_key` copy the other three got: it's auth-optional (`get_current_user_optional`), which only
    sets `request.state.user` when a token is actually presented (`app/deps/auth.py`) — plain
    `user_key` would raise `AttributeError` on every guest request. Added
    `app/cache/rate_limit.py::user_or_ip_key` (keys on `user.id` when `request.state.user` is set,
    falls back to `ip_key`'s bucket otherwise) and wired `rate_limit(30, 60, user_or_ip_key)` in,
    placed after `current_user`'s `Depends(get_current_user_optional)` in the signature so the
    limiter reads `request.state.user` after it's actually set, not before.

    Manager/admin CRUD (`20/60` uniform across campaigns/album/ticket-type/genre/merch) and
    admin-sensitive actions (`make-admin`/`create-manager`, `3/60`) were reviewed and left as-is —
    authenticated, privileged, not a normal-usage friction point.
46. **Benchmarking `GET /products/store-page` surfaced a latency-under-concurrency question, not
    yet resolved.** Two local runs against the new `30/60` limit: concurrency 1 (15s) gave
    p50/p90/p99/max of 76/88/111/680ms; concurrency 3 (20s) gave 133/220/1735/1853ms — the tail
    grows sharply with concurrency while throughput barely does (~9.7 → ~11.6 req/s, nowhere near
    3x). Confirmed via `grep` that every one of the 161 route handlers (163 today) across `app/router` is
    plain `def`, not `async def` (the sole `async def` in the tree, `payment.py::_raw_body`, is an
    async dependency for the webhook's raw-body read, not a route handler) — matches
    `architecture.md` §2 exactly, no doc drift there.

    An initial theory (thread-pool/DB-connection-pool contention) doesn't hold up:
    `app/db/session.py` sizes the pool at 10 connections (`pool_size=5, max_overflow=5`) against
    the ~40-thread FastAPI threadpool specifically so a handful of connections serve many
    concurrent requests — 3 concurrent requests is nowhere near either limit, and §2's whole point
    in moving off `async def` was to let requests genuinely run concurrently rather than queue.
    Better-supported, still-unconfirmed hypothesis: CPython's GIL — blocking Redis/Postgres I/O
    releases it while waiting, but the CPU-bound work around it (Pydantic validation, msgpack
    pack/unpack, JSON encoding) doesn't, so concurrent threads can see GIL hand-off delays that a
    single sequential caller never triggers. The pre-existing cold-cache-miss theory (one real
    Postgres round-trip among the cache-hit responses) is separate and still unconfirmed either.
    Neither has been isolated: `benchmark/bench.py`'s `Results` currently blends `200`/`429`
    latencies into one set of percentiles, which hides which requests were actually slow. Next
    step, not yet done: split latency tracking by status code (or add per-request timestamps to
    the CSV output) before drawing a firmer conclusion — flagging so this doesn't get miscited as
    a settled finding.

    **Update — per-status split built and run** (`bench.py` now reports percentiles per status
    code and writes `timestamp,status,latency_ms` rows). Findings, local Docker Compose on Windows:
    - **Floor**: a `429` (one Redis `INCR`+`TTL`, no DB) costs ~88ms p50 at concurrency 1. Redis is
      on the Compose network, so this is environment overhead (Docker Desktop port forwarding,
      single `uvicorn --reload` process), not cache cost. It applies to every request and doesn't
      carry over to Render.
    - **Warm cache-hit cost**: `200` p50 102.6ms vs `429` p50 87.6ms at concurrency 1, so the
      Redis `GET` + msgpack unpack + `StorePageRead` validation + response encoding adds ~15ms.
    - **Under concurrency 3**, `200`s degrade far more than `429`s (p50 ×3.2 vs ×1.4). Direction
      fits the GIL hypothesis (the `200` path has more CPU work), but ~15ms of extra work doesn't
      explain ~230ms of extra latency on its own.
    - **Confound the split exposed**: with a `30/60` per-IP budget, every `200` lands in the first
      seconds of a run and every `429` after, so the comparison is also warm-up vs. steady state.
      At concurrency 3, exactly 3 of 30 `200`s sit above the 688ms p90, which fits a **cache
      stampede**: `CacheService.get_cached_store_page` has no rebuild lock, so N concurrent misses
      all run `ProductService.get_store_page` and all `setex` the same key. Harmless at N=3, but
      at real traffic it repeats every `TTL_SECONDS` (5 min) expiry. **Confirmed** with a cold run
      (`products:store_page` deleted first, concurrency 3): the 3 slowest `200`s were requests
      #1-3, started within 53ms of each other, each ~1.0-1.1s. All three started before any
      finished, so all three necessarily missed the cache and rebuilt it.
    - **The stampede only explains the tail, not the median.** Once the cache was warm (requests
      #4-30), `200`s still took ~300-500ms at concurrency 3 against ~100ms at concurrency 1,
      roughly 3× for 3× the concurrency. Together with throughput barely rising with
      concurrency, this looks like requests are being handled nearly one at a time somewhere.
      Where is still open: the local environment (Docker Desktop networking on Windows,
      `--reload`) and CPU work under the GIL are both candidates. Running the app outside Docker
      without `--reload` would separate them.
    - **Unexplained**: runs cover less time than `--duration`. The cold concurrency-3 run's
      requests span 12.7s of a 20s duration, with no unmeasured gaps inside that span (each
      worker's summed latency ≈ 12.65s). So the missing ~7s falls before the first request or
      after the last one. An earlier concurrency-1 run showed the same thing (34 requests in 15s,
      ~3.5s measured).

47. ~~**Any logged-in user could update or delete any shipping address**~~ — **FIXED**.
    `ShippingService.update_address`/`delete_address` filtered on `user_id==user_id` — the Python
    argument compared with itself, always `True` — instead of `ShippingAddress.user_id==user_id`,
    so the only real filter was the address id. Confirmed over real HTTP: a second fan's `PUT`
    and `DELETE` on the first fan's address both returned `200`. The mocked-`Session` unit tests
    couldn't catch it: a `MagicMock` `.filter()` accepts any condition. Separately,
    `GET /shipping_addresses/fetch_byid/{address_id}` had no auth dependency at all and returned
    `500` for every caller (its `user_key` rate limiter reads `request.state.user`, which only
    `get_current_user` sets); its query didn't filter by owner either, so fixing the 500 alone would
    have exposed every address by id. Now requires auth and filters by owner — anyone else's id is
    a `404`. `docs/api-spec.md` updated (🔓 → 🔒). Regression tests:
    `tests/integration/marketplace/test_shipping_addresses.py` — 5 of its 10 tests fail against
    the old code.

48. ~~**The manager/admin settings-page reads had no auth and no server-side company scoping**~~ —
    **FIXED** (`docs/bugs.md` #29). `GET /products/manager-products-page`,
    `/products/manager-product-form-page`, `/idols/manager-idols-page`,
    `/idols/manager-idol-form-page`, `/groups/manager-groups-page` and
    `/concerts/manager-events-page` were callable anonymously (confirmed over HTTP: a deactivated
    idol and an unlisted product came back to a caller with no token), and the two products pages
    took any `company_id` from the query string. All six now require `require_manager_or_admin`
    and `rate_limit(30, 60, user_key)` (the manager/admin tier, `architecture.md` §3), matching
    `GET /order/manager-orders-page`. A manager only receives their own company's rows:
    - the products pages pin `company_id` to the manager's company (an admin may still pass one,
      or omit it for every product) — these caches were already keyed by company;
    - the idol, group and events pages keep one all-company Redis entry, and the router filters
      it per request through pure `scope_manager_*` helpers on each service, so cache keys and
      write-side invalidation are unchanged; the product form page's idol/group pickers are
      filtered the same way.
    Venues, idol colors and categories are shared across companies and stay unfiltered.
    Frontend impact (every call must send the token; client-side company filtering can go):
    `docs/frontend-tasks/manager-pages-and-address-auth.md`. Tests:
    `test_permissions.py::test_manager_settings_page_role_gate` (401/403/200 for all seven
    manager pages), plus manager-vs-admin scoping tests in `test_idol_group_management.py`,
    `test_product_management.py` and `test_ticket_and_concert_endpoints.py`.

49. ~~**IP rate limits could be bypassed with a forged `X-Forwarded-For`**~~ (`bugs.md` #7) —
    **FIXED.** `ProxyHeadersMiddleware(trusted_hosts="*")` set
    `request.client.host` from the leftmost header entry, which the client writes, so rotating it
    gave every request a fresh bucket. Now:
    - `main.py` no longer installs the middleware. `rate_limit.client_ip()` is the only place
      that decides the visitor's address: the entry `TRUSTED_PROXY_HOPS` from the right of
      `X-Forwarded-For` (each trusted proxy appends one), falling back to the peer address when
      the setting is `0`, the header is too short, or the entry isn't an IP.
    - `POST /account/login` also allows only 5 failed attempts per email per 15 minutes, and
      `POST /profile/forgot-password` 3 requests per email per hour, both 429 past that. They
      count unregistered addresses too, so the 429 isn't an account-existence oracle.
    - Tests: `tests/unit/test_rate_limit.py` (`client_ip` cases, the two per-email limits) and
      `tests/unit/identity/test_auth_rate_limits.py`, which drives the real routers over HTTP with
      the database mocked — 11 logins with a rotating fake entry and one real IP → the 11th is 429.
      The `client_ip` and spoofing tests fail if the code reads the leftmost entry.
    - Verified with the unit suite only (594 passing) and ruff; the integration suite wasn't run
      locally for this change (no Postgres available) and is left to CI.
    - **Deployed and checked (2026-11-14):** the hop count measured on Render is 3 (visitor,
      Cloudflare, Render's proxy; the same through the custom domain and the `onrender.com` address),
      so `TRUSTED_PROXY_HOPS=3` there. Against production, 12 wrong-password logins with a
      different fake `X-Forwarded-For` and email each returned ten 401s, then 429. Re-measure if
      the proxy setup changes (`deployment.md` §7).
    - **Known limitations:** anyone who knows an email can lock its login for up to 15 minutes;
      an IPv6 client can still rotate addresses inside its own prefix; with the middleware gone
      `request.url.scheme` is `http` behind Render (nothing reads it today).

50. ~~**Unpaid orders could be marked shipped**~~ (`bugs.md` #26) — **FIXED**; and the fan
    cancel route (`bugs.md` #14) — **unregistered**.
    - A PayPal checkout creates the order's `shipping_status` row as `pending` before the payment
      is captured, and `ship_order` checked only that row. An abandoned or not-yet-captured order
      could be shipped, and the buyer notified, without paying. `OrderService._require_paid` now
      rejects any order whose status isn't `confirmed` with `400 order_not_paid`. It runs in
      `ship_order` (after the company-scope check) and in the admin `update_shipping_status` for
      every target status except `cancelled`, so an admin can still close out an unpaid order.
    - `PATCH /order/cancel/{order_id}` is removed from the router. It let a fan cancel their own
      paid order with no refund or restock, had no rate limit, and the frontend never called it.
      `OrderService.cancel_placed_order` is kept, unchanged and unreachable, for when cancellation
      is built properly.
    - Tests: new `tests/unit/marketplace/test_order_service.py` (both shipping paths for
      pending/cancelled/confirmed orders, and that no cancel route is registered; the guard tests
      fail if the check is removed). In `tests/integration/marketplace/test_order_fulfillment.py`
      the seeded order is now `confirmed` by default, with new cases for unpaid orders on both
      routes; the cancel-route tests are replaced by one asserting the route is gone.
    - Verified with the unit suite (604 passing) and ruff. The integration suite wasn't run
      locally for this change (no Postgres available) and is left to CI.
    - **Frontend follow-up:** the manager orders page still shows "Ship" for any order with a
      `pending`/`processing` shipping status; it should also require `status == "confirmed"`.
      Until then the button returns the `order_not_paid` error on an unpaid order. Handover, also
      covering the two per-email 429 codes from item 49:
      `docs/frontend-tasks/auth-limits-and-unpaid-orders.md`.

51. ~~**Deleting a product deleted its lines from past orders**~~ (`bugs.md` #2) — **FIXED**
    with a soft delete, the same pattern as groups and idols (item 17).
    - **Schema**, one migration per concern: `a1c5e7f9b3d2` adds `products.is_active` (not null,
      default true); `b3d7f1a5c9e4` changes `orders_items.product_id` from `ON DELETE CASCADE` to
      `RESTRICT`; `c5e9a3b7d1f6` does the same for `products.category_id`. The two `RESTRICT`s are
      the backstop: the database now refuses to delete a product that has been ordered, or a
      category that has products, whatever the code does.
    - **Delete** (`DELETE /products/delete/{id}`) sets `is_active = false` and removes the product
      from every cart. **Reactivate** is a new `PATCH /products/activate/{id}`, same company
      scoping.
    - **Reads:** fan-facing reads filter to active products — `/products/all`, `store-page`,
      `search`, `filter`, `pagination`, a product's own detail page (404 once deactivated), the
      recommendations on other detail pages, and the product list on a group detail page. The two
      manager pages still list deactivated products, with a new `is_active` field on each row, so
      they can be reactivated. Edit, image upload and the sales page work on a deactivated product.
    - **Buying:** `add_to_cart` answers 404 for a deactivated product; checkout raises
      `ProductUnavailableError` (`400 product_unavailable`) if the cart still holds one, which
      can only happen in the window between reading the cart and locking the products.
    - **Categories:** `delete_category` refuses with `400 category_in_use` while the category has
      any product, active or not. Before, the cascade deleted the products and their order lines.
    - **Tests:** unit tests for delete/reactivate, the cart guard and the category guard.
      Integration tests in `test_product_management.py`: order lines and sales survive a delete;
      the product disappears from every fan-facing read and stays on the manager pages; carts are
      emptied; checkout rejects a deactivated product; reactivation and its scoping; a raw SQL
      `DELETE` of an ordered product, and of a category with products, raises a foreign-key error.
      `test_orders_concurrency.py`'s cleanup deleted a category and relied on the cascade; it now
      deletes the category's products first.
    - **Verified:** 611 unit and 402 integration tests pass against local Postgres and Redis, ruff
      clean.
    - **Known limitations:** a PayPal order still pending when its product is deactivated can be
      captured (`bugs.md` #33). There is no way to hard-delete a product, even one that was never
      ordered. Group detail pages are cached for up to five minutes and only invalidated on
      product delete/reactivate, as before for other product edits.
    - **Frontend follow-up:** `docs/frontend-tasks/product-soft-delete.md`.

52. ~~**A user-keyed rate limit depended on the order of a route's dependencies**~~ (`bugs.md`
    #22) — **FIXED**.
    - `user_key` and `user_or_ip_key` read `request.state.user`, which only `get_current_user` /
      `get_current_user_optional` set. A route that listed `rate_limit(..., user_key)` before its
      auth dependency failed with a 500 on every call (the cause of #28), and one that listed a
      `user_or_ip_key` limiter first counted signed-in users in the guests' IP bucket.
    - `rate_limit()` now returns a limiter that depends on the right auth dependency itself.
      FastAPI resolves a dependency once per request, so routes that also declare it don't
      authenticate twice. A `user_key` limiter on a route with no auth dependency makes the route
      answer 401 without a token, instead of a 500. No route changed: all 54 routes using these
      key functions already listed auth first.
    - Tests: `tests/unit/test_rate_limit_auth_order.py` builds routes with the limiter listed
      first (and one with no auth dependency at all) against the real auth dependencies; all six
      tests fail against the old `rate_limit()`.
    - Verified: 617 unit and 402 integration tests pass against local Postgres and Redis, ruff
      clean.

53. ~~**No logging: `print()` only, and failed emails left no trace**~~ (`bugs.md` code smell) —
    **FIXED**.
    - New `app/config/log_config.py::configure_logging()`, called from `main.py` and
      `app/celery_app.py`: sets the `app` logger branch to the new `LOG_LEVEL` setting (default
      `INFO`) and adds a stdout handler (`time level logger: message`) when the root logger has
      none. In the Celery worker, Celery's own root handler takes over, so records appear once, in
      Celery's format. Library loggers stay at `WARNING`.
    - All 10 `print()` calls in `app/` are gone: the dev-mode email and FAQ question are logged at
      INFO; a failed email is logged with `logger.exception` (traceback included); a failed or
      cut-off FAQ answer is a warning; a Redis error in the rate limiter is a one-line warning
      without a traceback.
    - Tests: `tests/unit/test_log_config.py` (level from settings, one stdout handler, an existing
      root handler is kept, libraries stay at WARNING); the email-sender, FAQ and rate-limiter
      tests now assert on log records instead of printed output.
    - Verified: 623 unit and 402 integration tests pass against local Postgres and Redis, ruff
      clean. In the containers, an app record printed in the new format under the API, debug and
      library INFO records stayed hidden, and with Celery's logging set up a record came out once
      in Celery's format; the worker restarted cleanly. A real email task wasn't run, to avoid a
      Resend send.
    - **Still open:** failed emails are logged but not retried. Retrying would need
      `send_email` to raise and the Celery task to retry, which risks duplicate emails if a send
      half-succeeds. Item 56 made queueing an email best-effort too; neither step retries.

54. ~~**Changing the password kept old sessions; reset links were reusable until expiry**~~
    (`bugs.md` #18, #19) — **FIXED**, no migration.
    - **#18:** `change_password_process` revokes every refresh token in the same commit as the new
      password, and `PUT /profile/change-password` then calls `AuthService.create_tokens` and
      answers like `POST /account/refresh` (`access_token` in the body, new `refresh_token`
      cookie). A stolen refresh token dies; the caller stays logged in, provided the frontend
      sends the request with credentials and uses the new access token (frontend task in
      `docs/frontend-tasks/password-session-and-reset-links.md`). Until then the old behaviour
      degrades safely: the user is logged out when their access token expires.
    - **#19:** a reset token carries `pwd`, a truncated SHA-256 of the password hash it was issued
      against (`jwt_manager.create_password_reset_token(user_id, hashed_password)`). `verify_rtoken`
      compares it with the current hash (`hmac.compare_digest`) and rejects a mismatch as
      `401 invalid_token`. Setting a password through the link changes the hash, so the link is
      single-use; a change through `change-password` kills outstanding links too. The bcrypt hash
      itself never appears in the token. Links emailed before this deploy have no `pwd` and are
      rejected; they'd have expired within `EMAIL_TOKEN_EXPIRE_MINUTES` anyway.
    - Tests: new `tests/unit/identity/test_jwt_manager.py` (round trip, hash not in the token, old
      tokens without `pwd` rejected, token types not interchangeable, expiry); updated
      `test_user_service.py` (revocation on change, mismatched fingerprint rejected). Integration
      in `test_profile.py`: the old refresh token is refused after a change and the new one works;
      a wrong old password leaves the session alone; a reset link works once; a link dies when the
      password changes another way. The three behaviour tests fail against the old code.
    - Verified: 629 unit and 406 integration tests pass against local Postgres and Redis, ruff
      clean.
55. ~~**Abandoned PayPal checkouts locked fans out of a concert and piled up as pending orders**~~
    (`bugs.md` #12, #27) — **FIXED without a scheduled job**.
    - A pending PayPal checkout holds no seat and no stock (both change only at capture), so a
      stale one only hurts the fan who left it, and only when they come back. It's cleaned up at
      those two moments:
      - **Next checkout:** `checkout_ticket` cancels the fan's own pending direct-sale PayPal
        checkout for the same concert (`TicketService._release_stale_paypal_ticket`), and
        `OrderService.checkout` cancels their own pending PayPal orders
        (`_release_stale_paypal_orders`), both inside the checkout's single transaction.
      - **PayPal "Cancel":** new `POST /payment/paypal/cancel/{pg_order_id}`
        (`PaymentService.cancel_paypal_payment`), owner-only, 404 like capture otherwise.
      - Both go through `PaymentService.cancel_pending_paypal_payment`: payment `cancelled`, plus a
        direct-sale ticket `cancelled`, or an order and its shipping status `cancelled`.
    - **Locking:** payments are locked first (`with_for_update(of=Payment)`), then the ticket or
      order, the same order `finalize_paypal_payment` uses, so a cancel and a capture of the same
      payment serialize instead of deadlocking. The pending status is part of the locking query,
      so a payment captured while the cancel waited drops out and is never overwritten. The ticket
      release runs before `checkout_ticket` locks the ticket type for the same reason. A cancelled
      payment can't be captured afterwards: capture only accepts a pending one.
    - **Lottery wins** are never released by a direct-sale checkout. Cancelling one at PayPal
      cancels the payment but keeps the ticket `pending_payment`, so the win keeps its seat until
      its deadline.
    - Tests: `tests/integration/marketplace/test_abandoned_paypal.py`, 17 tests over real HTTP and
      Postgres with PayPal mocked — release on the next checkout for tickets and orders, a released
      payment refusing capture, the cancel endpoint for tickets, orders and lottery wins, and guards
      for what must not change (paid tickets, other fans, lottery wins, confirmed orders, captured
      payments).
    - Verified: 626 unit and 419 integration tests pass against local Postgres and Redis, ruff
      clean.
    - **Still open:** rows left by a fan who never returns stay `pending` (they block nothing);
      pending orders still count toward the resale cap (#13); unpaid lottery wins still need a
      scheduled sweep, since they do hold seats (§8). Frontend task:
      `docs/frontend-tasks/paypal-cancel-page.md`.

56. ~~**A Redis outage turned cached pages and committed writes into 500s**~~ (`bugs.md` #11) —
    **FIXED**.
    - **Timeouts** (`app/cache/redis_client.py`): connect and socket timeouts of
      `REDIS_SOCKET_TIMEOUT` (1 s), and one immediate retry instead of redis-py 7's default of
      three with exponential backoff. Measured in the container against an unreachable host:
      about 11 s per call before, about 2 s now; a healthy call stays around 1 ms. Celery's broker
      connection keeps its own settings: the worker blocks on Redis by design.
    - **Reads** (`app/cache/guards.py`): all 18 `get_cached_*` methods read and write through
      `cache_get` / `cache_set`. A Redis error is a miss, answered from Postgres, and a failed write
      is skipped; each logs one warning with the key.
    - **Cache clears:** all 16 `delete_cached_*` methods carry `@best_effort` (`functools.wraps`,
      so name and signature survive): a Redis error is logged with the method's name and the call
      returns `None`. Any other exception still raises. They run after a commit, so the response
      reports the committed write; a skipped clear can leave a page stale for up to `TTL_SECONDS`
      (5 minutes), or not at all if Redis restarted empty.
    - **Emails:** the 6 transactional emails go through `app/utils/email_dispatch.py::dispatch_email`,
      which logs (recipient and subject) and drops an email the broker can't take.
    - **Lottery draw:** `PUT /concerts/lottery-draw/{id}` answers 503 when the task can't be queued,
      and only notifies the company's managers that a draw started after it was queued.
    - Tests: `tests/unit/test_redis_client.py` (timeouts, one retry); `tests/unit/test_redis_outage.py`
      (the three guards, every cache clear with Redis down, two cached reads falling back,
      `dispatch_email`); `tests/integration/test_redis_outage.py` over real HTTP with Redis and the
      broker down (store page, concert detail, order and ticket checkouts, a manager edit, the
      lottery draw), each with a healthy-path guard. 11 existing unit tests that mocked
      `celery_app.send_task` per module now mock `dispatch_email`.
    - Verified: 663 unit and 431 integration tests pass against local Postgres and Redis, ruff
      clean.
    - **Known limitations:** emails sent during an outage are lost (an outbox would fix that);
      Celery's publish retry policy is left at its default, so a broker outage can add a short
      delay before `dispatch_email` gives up; the rate limiter fails open, so limits don't apply
      while Redis is down.

57. ~~**A lottery draw that had committed was reported to managers as failed**~~ (`bugs.md` #25) —
    **FIXED**, written by hand from `docs/plans/lottery-draw-post-commit.md`.
    - The commit is the boundary. `LotteryDrawService.draw_lottery` now ends at `commit_or_raise` and
      returns the `LotteryResult`; it no longer clears the cache or notifies managers of
      completion. Before, anything after the commit (the cache clear when Redis was down, or the
      completion notification's own commit) raised into the task's single `except`, which rolled
      back, told managers the draw *failed*, and made Celery record a failure, even though winners
      already had their tickets. A retry then answered "no open lottery campaigns".
    - `draw_lottery_task` (`app/tasks/lottery.py`) has two levels. The inner `try` covers only the
      draw: on an error it rolls back, then, in its own guard, notifies managers of the failure
      (skipped if the concert no longer exists) and re-raises the original error, so a failing
      notification (a dropped connection, say) is logged and can't replace it. After the draw
      succeeds, `_after_draw` runs outside that `try`, with the cache clear and the completion
      notification each in their own catch-all: a failure is logged with its traceback and nothing
      reaches the failure path. The concert id is parsed before a session is opened, so a
      malformed id can't leak one.
    - **Tests:** `tests/unit/test_tasks.py` (a failing completion notification or cache clear
      doesn't fail the draw, and a failing cache clear still sends the notification; the steps run
      after the draw, for that concert, and not at all when the draw fails; a failing failure
      notification or concert lookup doesn't mask the draw error; a malformed id opens no
      session). `tests/unit/events/test_lottery_draw_service.py` now asserts the service commits and
      leaves both steps to the task. Mutation-checked: with the steps moved back into the
      failure path, three of the task tests fail.
    - Verified: 670 unit and 431 integration tests pass against local Postgres and Redis, ruff
      clean.
    - **Known limitation:** the completion notification isn't retried. If it fails, managers get no
      completion notice; the outcome is still on the results page
      (`GET /lottery_entries/concert/{concert_id}/results`).

58. ~~**The resale cap counted cancelled orders**~~ (`bugs.md` #13) — **FIXED**, written by hand.
    - The 3-unit-per-product cap (resale-capped categories) summed a fan's past order lines with
      no filter on order status, so a cancelled order kept using it up: a declined mock payment, or
      a PayPal checkout the next checkout cancelled (item 55). A fan who wanted 2 units, abandoned
      a PayPal checkout and retried got "would exceed the cap" while owning none.
    - **Rule:** count the orders that still stand — confirmed and pending — and not cancelled.
      Pending orders keep counting on purpose: a pending PayPal order reserves its units, so
      several of them can't each pass the cap and then all be captured (capture doesn't re-check
      it). A fan's own stale pending PayPal orders are cancelled at their next checkout, before
      the cap check, so an abandoned one never blocks the retry.
    - **Two places, kept in step:** `OrderService._units_already_ordered` (the query that used to
      sit inline in `checkout`) and the trigger function `fn_enforce_resale_cap`, replaced in
      migration `e8b4d6f0a2c5` with `AND o.status != 'cancelled'` added to its sum. The advisory
      lock from `d4a7c9e2f1b5` is kept, and `downgrade()` restores that version exactly. If only
      the service changed, the trigger would still reject the insert.
    - **Tests:** `tests/integration/marketplace/test_resale_cap_status.py`, 14 tests: the helper in
      isolation, the trigger by inserting lines directly, and end to end through
      `POST /order/checkout` (a declined payment, an abandoned PayPal checkout and its retry), with
      guards for what must not change (confirmed and pending orders count, the 4th unit is
      refused, other fans and uncapped products are unaffected). The existing concurrency tests
      (`test_resale_cap_concurrency.py`) stay green. The migration round trip was checked on the
      test database: after `downgrade` the trigger has the lock and no status filter, after
      `upgrade` both.
    - Verified: 670 unit and 445 integration tests pass against local Postgres and Redis, ruff
      clean.
    - **Known limitations:** a pending order left by a fan who never returns keeps counting toward
      their own cap until their next checkout. The comparison uses `!=`, so an order with a `NULL`
      status (impossible through the ORM) would not count.

59. ~~**A PayPal capture whose goods were gone left the ticket or order pending**~~ (`bugs.md` #31,
    #33) — **FIXED**.
    - `finalize_paypal_payment` re-checks availability before capturing, but when the direct-sale
      tier had sold out or a product was short it returned `None`: the fan, who had already
      approved on PayPal, got a 404 and the ticket or order stayed `pending`. A product taken off
      sale (item 51) wasn't checked at all, so the order was captured and confirmed.
    - Now all three cases go through `PaymentService._fail_uncapturable_payment`: it ends the payment
      as `failed` and releases the ticket or order and its shipping status (the same helper as the
      PayPal cancel, item 55, which gained a `final_status` argument), commits, and returns the
      payment. Nothing is captured, so no money moves, and the endpoint answers 200 with
      `status: "failed"` like a declined capture. A lottery win is untouched: its seat was counted
      at the draw, so a full tier is normal there. A later capture or webhook finds the payment no
      longer pending and does nothing.
    - **Tests:** `tests/integration/marketplace/test_paypal_capture_unavailable.py` (sold-out
      tier, short stock, deactivated product, each with PayPal never called and the stock
      unchanged; guards for a normal ticket and order capture, a fully allocated lottery tier and a
      declined capture), and three unit tests in `test_payment_service.py`. The three feature
      tests fail against the old code.
    - Verified: 672 unit and 452 integration tests pass against local Postgres and Redis, ruff
      clean.
    - **Known limitation:** the response has no reason field, so the frontend can't tell "sold out"
      from a declined capture. Frontend task: `docs/frontend-tasks/paypal-capture-failed.md`.

60. **Quick wins: real page totals, no hang when the broker is down, Redis restarts** (`bugs.md` #23
    in part, #11 follow-up).
    - `count` on the five paginated endpoints (`/products/pagination`, `/products/filter`,
      `/order/manager-orders-page`, `/products/{id}/sales`, `/tickets/concert/{id}/sales`) is now the
      total across pages, not the page length. `ProductService.pagination_process` and
      `filter_products` return `(rows, total)`. The manager orders page's memory use is item 62.
    - `dispatch_email` and the lottery-draw trigger call `send_task` with `ignore_result=True,
      retry=False`. Without them each call subscribed to the result backend and retried the
      publish, so a down broker hung the request for minutes; now it fails in about 6 s (the
      4 s broker connection timeout) and the existing handlers log it (email) or answer 503 (draw).
    - `redis` has `restart: unless-stopped` in `docker-compose.yaml`, like `app` and `worker`; a
      stopped Redis container had hung the integration suite.
    - **Tests:** total-count assertions in the unit and integration suites for the product and
      order pages; the two `send_task` assertions check the new options.
    - Verified: 672 unit and 452 integration tests pass, ruff clean.

61. **Order item names and PayPal gateway errors** (`bugs.md` #34, #36; #35 is item 63).
    - `OrderItem` in the order responses has `product_name`, from a property on the model that
      reads the product row, so a deactivated product keeps its name in the fan's past orders. The
      two fan order queries load the product with the items.
    - `PaymentService._create_paypal_order` turns `httpx.HTTPError` into `PaymentGatewayError`
      (`app/exception/checkout.py`, 502, `payment_gateway_unavailable`), answered by an app-level
      handler. It covers the order, ticket and lottery checkouts, which share it. The request
      aborts before anything is committed; the cart and stock are untouched. `capture_order` and the
      webhook still raise bare `httpx` errors; that half is folded into `bugs.md` #8.
    - **Tests:** `tests/integration/marketplace/test_order_item_name_and_gateway.py` (name on the
      three order endpoints, name after deactivation, a connection error and a 401 each give 502
      with no order, payment or cart change).
    - Verified: 673 unit and 456 integration tests pass, ruff clean.
    - Frontend: `docs/frontend-tasks/order-item-name-and-gateway-error.md`.

62. **The manager orders page works in SQL** (`bugs.md` #23, the rest of it).
    - `get_manager_orders_page` loaded every product, resolved each one's company in Python, and
      pulled every matching order id into memory just to count and page them. Now
      `OrderService._company_products_query` selects the company's products (own and ownerless; the
      owner is the detail row's idol, else its group) as one SQL query, the page is filtered,
      counted and sliced in the database, and only the page's orders and their products are loaded.
      Same results and scoping as before.
    - **Tests:** the existing manager orders tests (company scoping, pagination, admin view) pass
      unchanged. Verified: 675 unit and 456 integration tests, ruff clean.

63. **Forgot-password per-IP limit raised to 8/min** (`bugs.md` #35).
    - `POST /profile/forgot-password` had `rate_limit(3, 60, ip_key)`, so one user's 4th request
      within a minute hit the per-IP 429 (no `code`) before the per-email limit (3/hour) could
      answer `too_many_reset_requests`. At 8/min the per-email limit answers first for a single
      user; the per-IP limit still stops one IP from trying many addresses.
    - **Tests:** two in `tests/unit/identity/test_auth_rate_limits.py` (one IP and one email reach
      `too_many_reset_requests`; one IP and nine emails hit the per-IP limit at the 9th). Both fail
      at 3/min.
    - Verified: 675 unit and 456 integration tests pass, ruff clean.

64. **Refresh tokens are hashed at rest** (`bugs.md` #20).
    - `refresh_tokens.token` held the raw token, so anyone who could read the table (a backup, a
      leaked dump, a read-only DB user) could use every live session. The column is now
      `token_hash`: `create_tokens` stores `hash_refresh_token(token)` (SHA-256 hex,
      `app/utils/hashing.py`) and returns the raw value for the cookie; `verify_refresh_token` and
      `revoke_token` look up by hash. SHA-256 rather than bcrypt because the token is a random
      UUID4, not a guessable secret, and a deterministic hash keeps the lookup an indexed equality.
    - Migration `f2a6c8e0b4d1` hashes existing rows in SQL with the same digest
      (`encode(sha256(convert_to(token, 'UTF8')), 'hex')`) and renames the column, so nobody is
      logged out. Its downgrade can't recover raw tokens, so it deletes every row (everyone logs in
      again). Migration `a4c8e2f6b0d3` adds the unique index the model always declared but no
      migration had created, so each refresh was a table scan and uniqueness wasn't enforced.
    - One session per user is unchanged (a login still revokes the others).
    - **Tests:** `tests/integration/identity/test_refresh_token_storage.py` (the row holds the
      hash, the hash can't be used as a cookie, refresh and logout still work) and a unit test in
      `test_auth_service.py`. The three storage tests fail when the hash is replaced by the raw
      token. The migration was checked by hand on a scratch database: a token inserted before the
      upgrade still logs in after it, the index exists, and downgrade then upgrade work.
    - Verified: 676 unit and 459 integration tests pass, ruff clean.

65. **A PayPal capture is judged by the capture's own status** (`bugs.md` #32).
    - `finalize_paypal_payment` took the capture response's top-level `status == "COMPLETED"` as
      paid. That is the order's status: a completed order can carry a `PENDING` capture (held for
      review, money not moved yet) or a `DECLINED` one, and both were confirmed as paid.
    - `PaymentService._capture_outcome` now reads `purchase_units[].payments.captures[].status`
      (`paypal_client.capture_status_from_response`): `COMPLETED` is paid; `PENDING`, or a
      completed order that lists no capture, is held by `_hold_pending_capture` (payment, ticket or
      order stay pending, stock and seats untouched, the capture id kept in `pg_payment_id`, a
      warning logged); anything else fails the payment as a declined capture did.
    - `capture_order` sends `Prefer: return=representation`. Without it PayPal may answer with the
      minimal form (`id`, `status`, `links`), which has no captures: no status to check and no
      capture id for refunds.
    - **Known limitation:** nothing settles a held capture yet. A later capture call or webhook
      re-captures and gets `ORDER_ALREADY_CAPTURED`; applying `PAYMENT.CAPTURE.COMPLETED` /
      `DENIED` from the webhook is part of `bugs.md` #8. The capture endpoint now answers
      `status: "pending"` in this case; the frontend shows that as failed until
      `docs/frontend-tasks/paypal-capture-pending.md` is done.
    - **Tests:** five in `test_paypal_capture_unavailable.py` (pending order, pending ticket,
      declined capture on a completed order, a completed order with no capture, and a guard for a
      completed capture) and three in `tests/unit/test_paypal_client.py`. The four feature tests
      fail against the old order-status check. Eight existing tests mocked a success as a bare
      `{"status": "COMPLETED"}`; they now mock the full response with a completed capture.
    - Verified: 682 unit and 464 integration tests pass with #20 merged, ruff clean.

68. **Test gaps closed: the PayPal client, a late lottery capture, and migrations both ways.**
    - `tests/unit/test_paypal_client_http.py` (20 tests): the OAuth token cache and its refresh
      margin, the live/sandbox host, the `create_order` body (amount, JPY, the frontend return and
      cancel URLs), error responses, and `verify_webhook_signature` (PayPal's SUCCESS/FAILURE,
      case-insensitive headers, a missing header or unparseable body refused without calling
      PayPal, an error from the verification endpoint raising rather than passing).
    - Two integration tests in `test_won_ticket_checkout.py`: a PayPal capture after a lottery
      win's deadline expires the ticket, releases the seat and never calls PayPal; a second late
      capture releases nothing. They surfaced `bugs.md` #37 (the payment is left `pending`).
    - `tests/integration/test_migrations.py`: on a scratch database, every migration downgrades to
      base and upgrades again, and the refresh-token hashing migration keeps a token inserted
      before it working. CI only ever ran `upgrade head`. The round trip found three old
      downgrades (`e063e15e6210`, `cc69b18aa506`, `a8b378fe0c4f`) that dropped their tables but not
      the enum types they created (`order_status_enum`, `payment_status_enum`,
      `payment_gateway_enum`, `shipping_status_enum`), so upgrading again failed. Their downgrades
      now drop them; upgrades are unchanged.
    - Verified: 702 unit and 468 integration tests pass, ruff clean.

69. **Expired unpaid lottery wins give their seat back on a schedule** (`bugs.md` #37 too).
    - A lottery winner who never paid kept the seat forever: it was only released when the fan
      came back after `payment_deadline_at` (`checkout_won_ticket`) or a PayPal capture arrived
      late (`finalize_paypal_payment`).
    - `LotteryExpiryService` (`app/services/events/lottery_expiry_service.py`): `expire_win` is
      the one place a win is expired (ticket `expired`, `sold_quantity - 1`), now used by both lazy
      paths and by `sweep`. The sweep picks overdue `pending_payment` lottery tickets, then for
      each one locks in the order every payment path uses (payment -> ticket -> ticket_type) with
      `SKIP LOCKED`, re-checks the ticket under the lock, expires it, cancels its pending payments
      and commits, one ticket per transaction. A ticket whose payment another transaction holds
      (a capture in progress) is skipped and picked up on the next run. A second pass cancels
      pending payments left on already-expired tickets (the mock-gateway late path doesn't end
      them). Concert caches are cleared best-effort afterwards.
    - `bugs.md` #37: a late PayPal capture now also ends its payment as `cancelled`.
    - Scheduling: `app.tasks.maintenance.expire_unpaid_lottery_wins`, in `celery_app`'s
      `beat_schedule` every `LOTTERY_SWEEP_INTERVAL_SECONDS` (default 300). The worker runs Beat
      embedded (`celery worker --beat`, `Dockerfile`'s `/start-worker.sh`), so no new service is
      needed. Run only one worker with `--beat`; a second scheduler would only run the sweep twice,
      which is harmless.
    - **Tests:** `tests/integration/events/test_lottery_expiry_sweep.py` (15): expiry and seat
      release, running twice, wins not due / without a deadline / paid / direct-sale left alone,
      the lazy check after the sweep, pending PayPal payments cancelled, leftovers from the late
      mock path, a ticket whose payment is locked skipped then expired, the re-check under the
      lock (expired or paid meanwhile), a race of sweeps and late payments, the task and the Beat
      entry. Removing the #37 fix, `SKIP LOCKED` or the re-check each fails a test.
    - Verified: 702 unit and 483 integration tests pass, ruff clean.
    - **Not done:** re-drawing a released seat from the lost entries (`database-design.md` §5.2,
      "optionally"); the abandoned direct-sale PayPal checkout sweep from the roadmap.

70. **The load-test tool is finished, and found a stall under load** (`bugs.md` #38).
    - `benchmark/bench.py` (scaffolded with TODOs since items 45–46) now has its scenarios:
      `rate_limit` (one fresh client IP must get exactly the 30/min budget), `cached_reads` (events
      page, concert detail, store page, product detail), `product_store`, and the one-shot
      `checkout_contention` (every seeded fan buys the same tier at once, released together by a
      barrier; exactly `min(seats, fans)` may succeed and the rest must get `sold_out`). Checks fail
      the run with a non-zero exit. Latency is reported per HTTP status, with error codes counted.
    - `benchmark/seed_bench.py` seeds an isolated scenario and mints tokens (login is rate-limited
      and isn't what's measured) into a gitignored `plan.json`, and `check` reads the tier back from
      the database. `benchmark/run_local.sh` runs everything against a throwaway `<db>_bench`
      database and an API container with no host port, `TRUSTED_PROXY_HOPS=1` so `--spoof-ips` can
      simulate a crowd, and its own Celery broker DB. `benchmark/README.md` has the setup.
    - `_percentile` used `round()`, which rounds half to even and under-reported (p50 of five
      samples was the 2nd); it now uses `math.ceil`, the nearest-rank definition.
    - Baseline (laptop): rate limiter exact (30 allowed, a 429 costs ~2 ms); cached reads 646 req/s,
      p99 302 ms; 40 buyers for 25 seats -> exactly 25 bought, 15 `sold_out`, database consistent.
      At 100+ simultaneous buyers the API stalls (#38). No run oversold.
    - **Tests:** `tests/unit/test_benchmark.py` (21): percentiles, the per-status summary,
      placeholders, spoofed IPs, both checks, and both runners against an in-process fake API.
    - Verified: 723 unit tests pass, ruff clean; the scenarios ran end to end with
      `run_local.sh 40 25 50 10` (all checks passed) and `run_local.sh 200 25 50 15` (contention
      fails as described in #38).

71. **Analytics pipeline: an outbox, an exactly-once ETL and fact tables** (the ETL goal in §5).
    - **Outbox:** `domain_events` (migration `b7d1f5a9c3e2`) gets one row per business event, added
      to the same session as the change by `app/services/analytics/domain_events.py`, so it
      commits with it or not at all: `ticket.paid` (the four payment-success paths in
      `PaymentService`), `order.confirmed`, `lottery.entry_created` (`_stage_entry`) and
      `lottery.entry_decided` (the draw). Payloads carry what the facts need, so the ETL never reads
      OLTP rows that may have changed since.
    - **Facts:** schema `analytics` (migration `c9e3a7b1d5f4`) with `fact_sales_by_concert`
      (concert, Japan day, sale method → tickets, revenue), `fact_lottery_conversion` (concert →
      entries, wins, losses, paid wins) and `fact_fan_activity` (fan, Japan day → tickets, entries,
      orders, spend). No foreign keys to OLTP tables: facts are rebuilt from the outbox.
    - **ETL:** `AnalyticsEtl.run` claims a batch of unprocessed events (`FOR UPDATE SKIP LOCKED`),
      UPSERTs each one's contribution, and marks them processed in the same transaction, so an
      event counts exactly once even with concurrent runs or a crash halfway. `rebuild` truncates
      the facts and replays the whole outbox. `app.tasks.analytics.run_etl` runs every
      `ANALYTICS_ETL_INTERVAL_SECONDS` (60) on the worker's embedded Beat (item 69).
    - **Read side:** `GET /analytics/concerts/{concert_id}` (manager of the concert's company or
      admin): tickets sold, revenue, per day and sale method, and the lottery funnel with win and
      payment rates. Reads only the facts; numbers lag by up to one ETL interval.
    - **Tests:** `tests/integration/test_analytics.py` (20): exactly one event with its payload
      from every place a sale is recorded (a mock ticket, a PayPal capture of a direct ticket and of
      a lottery win, a mock order, a PayPal order capture; a repeated capture adds none), none for a
      declined payment or capture, none for a capture after a lottery deadline, none when the
      transaction rolls back, entry and draw
      events, the ETL arithmetic, Japan-day bucketing, re-runs, 4 concurrent runs over 300 events,
      a failure mid-batch leaving no partial facts, rebuild, unknown event types, the endpoint's
      scoping, the Beat entry. Claiming without the row lock double-counts and UTC days fail the
      tests. The migration round trip (item 68) covers both new migrations.
    - Verified: 702 unit and 503 integration tests pass, ruff clean. Removing any one of the five
      event writes in `PaymentService` fails a test.
    - **Not done:** history from before the outbox (no backfill from OLTP rows), refunds and
      cancellations after payment (no such events yet), merch sales per product, a dashboard.

72. **A burst of requests no longer stalls the API** (`bugs.md` #38).
    - Every route and dependency is synchronous, so FastAPI runs each as a separate hop on its 40
      worker threads, and a request's session keeps its pooled connection across those hops. Once
      threads + pool connections requests were in flight, every thread waited for a connection held
      by a request waiting for a thread, until `pool_timeout` failed them with 500 after 10 s.
    - `app/middleware/concurrency_limit.py` (`ConcurrencyLimitMiddleware`, innermost, so CORS and
      the 500 handler still wrap it) caps in-flight requests at `MAX_CONCURRENT_REQUESTS` (32,
      below the 40 threads). With fewer requests in flight than threads, a request holding a
      connection always finds a free thread, so the deadlock can't form. The rest wait in an
      `asyncio.Semaphore` holding no thread or connection; after `REQUEST_QUEUE_TIMEOUT_SECONDS`
      (10) they get a fast 503 `server_busy` with `Retry-After: 1`. `/` (the health check) is
      exempt. Startup warns if the cap isn't below the thread count.
    - Measured with `benchmark/` (same machine as item 70): 100, 200 and 400 simultaneous buyers all
      succeed (p99 0.67 s, 1.13 s, 1.90 s), 0 pool timeouts, 0 `server_busy`; before, 100 buyers
      gave 80 × 500. With the cap switched off (`MAX_CONCURRENT_REQUESTS=1000`) the stall returns
      exactly (80 × 500, 80 pool timeouts). Cached reads are unchanged (658 req/s, p99 308 ms), and
      200 fans for 25 seats → exactly 25 bought, 175 `sold_out`.
    - Not done, not needed at these numbers: ending the auth dependency's transaction before the
      handler runs, so idle connections don't wait for threads at all.
    - **Tests:** `tests/unit/test_concurrency_limit.py` (8): the cap holds and everyone queued is
      served, a long wait gets 503 with its code and `Retry-After`, exempt paths skip the queue, a
      failing request gives its slot back, non-HTTP traffic passes through, and the app is wired
      with a cap below the thread count.
    - Verified: 731 unit and 503 integration tests pass, ruff clean (with items 69–71 merged).

73. **Access hotfixes: phase 0 of the RBAC redesign** (`bugs.md` #39–#43,
    `plans/rbac-redesign.md`).
    - **#39:** `require_manager_or_admin` refuses a manager without a company with 403 `no_company`
      (`ApiHTTPException`), so a manager's `company_id` of `None` can no longer reach
      `_scoped_company_id` / the orders page, where `None` meant "every company".
    - **#42:** `_user_from_token` treats an inactive user like a missing one (401);
      `AuthService.authenticate_user` and `verify_refresh_token` refuse one too. Login answers like a
      wrong password.
    - **#40:** `ManagementCompanyService.delete_company` refuses a company that still has concerts,
      idols, groups or managers with 409 `company_not_empty`. Before, the ORM nulled the children's
      `company_id`: a 500 for the `NOT NULL` ones, orphaned managers (#39) for the rest.
    - **#41:** ownerless products (no album/merch detail) belong to the platform.
      `ProductService._manager_scope_violation` treats them as no company's; the product and order
      pages take `include_ownerless` (true for admins, false for managers; the product pages cache
      the two separately, `:own` key suffix); a manager ships only orders with their own company's
      products; `POST /album_details/add` and `/merch_details/add` refuse managers (the product has
      no detail yet, so it is ownerless); `POST /products/bulk_products` is admin-only. Admins still
      see ownerless products with whichever company they pick, so the admin UI keeps them.
    - **#43:** `GET /tickets/{id}` is for the holder or an admin, checked in
      `TicketService.get_ticket_for_user`; the router no longer checks roles itself.
    - **Intended behaviour changes, tests rewritten:** a manager no longer sees or ships orders for
      ownerless products (`test_ownerless_product_order_shippable_by_admin_only`,
      `test_ownerless_product_orders_show_on_admin_pages_only`), no longer deletes them
      (`test_delete_scoping`) and no longer finds them on the manager product pages.
    - **Tests:** `tests/integration/identity/test_access_lifecycle.py` (18: the six manager pages
      before and after the company is deleted, a write, an admin, and a deactivated account's
      token, login and refresh), `tests/integration/talent/test_company_delete_guard.py` (5),
      `tests/integration/marketplace/test_ownerless_products.py` (6), one more in
      `test_permissions.py` (#43), and two unit tests (the 409 path; the separate cache entries).
      Each fix's tests fail without it.
    - Verified: 733 unit and 533 integration tests pass, ruff clean.
    - **Not done (later phases):** the database backstops (`ON DELETE RESTRICT`, `CHECK`
      constraints), company soft deactivation, an endpoint to deactivate users, and opening
      `GET /tickets/{id}` to the ticket's company through `buyer.read`.

74. **Phase 1 of the RBAC redesign: one authorization module, no change in behaviour**
    (`plans/rbac-redesign.md` §3.5, phase 1).
    - **`app/authz`**: `Permission` (company / shared / platform), `ROLE_PERMISSIONS` (the §3.4
      matrix; `editor` is what a manager could already do), `Principal.from_user` (a manager with a
      company is an `editor` until company roles are stored, phase 2), `CompanyScope`,
      `authorize` / `authorize_shared` / `scope_for` (raise `ForbiddenError`; `authorize` takes a
      lazy company lookup so an admin's request makes none), `ownership.py` (the company resolvers,
      moved verbatim from the services), and `deps.require(permission)`, the route gate.
    - **Services:** the twelve `_manager_scope_violation` copies, the draw service's own check and
      the inline company checks (ticket sales, analytics, `add_with_detail`) are `authorize` calls
      with their old messages; the five `scope_manager_*_page` filters use `scope_for` and deny by
      default; shipping uses `order.fulfil`. Three identical idol/group-to-company helpers are one
      `company_of_artist`.
    - **Routers:** all 78 gated routes declare a permission; `require_admin` and
      `require_manager_or_admin` are deleted. No router compares roles any more: the products and
      orders pages take a `CompanyScope`, and `PUT /concerts/lottery-draw/{id}` calls
      `ConcertService.get_drawable_concert` instead of the service's private helper. The draw task
      checks `lottery.draw` again when it runs.
    - **Route coverage test** (`tests/unit/test_route_permissions.py`): every route needing a user
      is gated or on an explicit list of the user's own routes, and each gate matches a table.
      Removing one gate fails it, naming the route.
    - **One behaviour change, its own commit:** `POST /products/add_product` is admin-only
      (`platform.catalog`). It creates a product with no detail, which phase 0 made platform-owned,
      so a manager could create one and then not manage it. Phase 0 had closed `bulk_products` and
      missed this route; mapping every route to a permission surfaced it (`bugs.md` #41).
    - **Proof of no behaviour change:** `tests/integration/test_permissions.py` is unchanged from
      `develop` and passes; so does the rest of the suite.
    - **Tests:** `tests/unit/test_authz.py` (122: the matrix as a table, scopes, the no-company,
      ownerless and shared-lookup rules, the lazy lookup, the gate's refusals),
      `test_route_permissions.py` (3), one integration test for `add_product`.
    - **Review of phases 0–1, fixed on this branch:** `POST /profile/make-admin` clears the
      promoted user's `company_id`, and the company delete guard counts managers only, so a former
      manager promoted to admin no longer blocks it forever; the guard locks the company row
      (`Session.get(..., with_for_update=True)`), so a manager or talent added concurrently makes
      it wait and refuse instead of being orphaned; its 409 no longer asks for an impossible
      cleanup. Album/merch detail writes clear every cache that depends on who owns a product
      (`CacheInvalidation.delete_cached_product_ownership_views`). `include_ownerless` is a
      required keyword everywhere, so no caller gets ownerless products by default. An inactive
      user holds no permission and isn't an admin (`Principal.active`), so the Celery draw refuses
      a user deactivated after queueing, and a user deleted since is refused before the draw.
      History left the authz comments. Each fix has a test that fails without it.
    - Verified: 862 unit and 538 integration tests pass, ruff clean.
    - **Not done (later phases):** `users.company_role` and the `owner` / `viewer` roles (phase 2),
      invitations and team management (phase 3), the audit log (phase 4), permissions in
      `/profile/me` and the 403 body (phase 5). Until phase 2 every manager is an editor.

75. **Phase 2 of the RBAC redesign: company roles stored, company deletes restricted, companies
    deactivatable** (`plans/rbac-redesign.md` phase 2).
    - **Migrations** (one concern each): `33f46beaa058` `company_role_enum` + `users.company_role`;
      `5923efdf2e5a` backfill (every manager with a company becomes `editor`, exactly a manager's
      old powers; non-managers lose a leftover `company_id`); `7844a3f619ea` the two `CHECK`
      constraints (company and role together, only on a manager); `108c4483375a`
      `users.company_id` and `cabcc08c0e0e` `concerts.company_id` → `ON DELETE RESTRICT`;
      `4dec1d3469bc` `management_companies.is_active`.
    - **Code:** `Principal.from_user` reads the stored role (owner / editor / viewer), and a manager
      of a deactivated company holds nothing; the route gate answers 403 `company_inactive`.
      `get_current_user` loads the company in the same query. `PATCH
      /management_companies/deactivate|activate/{id}` (admin); public pages are unchanged.
      `create-manager` takes an optional `company_role` (default `editor`); `make-admin` clears both
      company columns; `/profile/me` shows `company_role`. `ManagementCompany.staff` / `.concerts`
      are `passive_deletes="all"`, so the database's `RESTRICT` is the backstop.
    - **Fixtures:** the test seeds and the dev seed scripts set `company_role` (the seeded managers
      are their companies' owners). The concert scenario cleanup deletes concerts before the
      company; the #39 test builds its company-less manager directly, since deleting a company with
      managers is now refused by the database.
    - **Tests:** `tests/integration/identity/test_company_roles.py` (21: viewer, owner, editor on
      real routes; create-manager's role; `/profile/me`; the `CHECK` constraints; raw deletes hitting
      `RESTRICT`; deactivation and reactivation), the backfill migration on pre-phase-2 rows and its
      downgrade, and the unit matrix reading stored roles. Ignoring the stored role or the company's
      state fails them.
    - Verified: 867 unit and 560 integration tests pass, ruff clean, the migration chain goes down
      to base and up again.
    - **Rollout:** after `alembic upgrade head`, every manager is an `editor` and no company has an
      owner; owners can be created with `create-manager` now, and existing editors promoted once
      phase 3 adds `PATCH /admin/users/{id}`.
    - **Not done:** M7 (drop `users.is_admin`) waits for a later release; invitations and team
      management (phase 3); the frontend's use of `company_role` (F1).

76. **Phase 3 of the RBAC redesign: invitations, company teams, admin user management**
    (`plans/rbac-redesign.md` phase 3).
    - **Migration:** `0f0df8bcf162` `company_invitations` (`database-design.md` §3.23): token
      stored as a SHA-256 hash, one pending invitation per email per company (partial unique index),
      at most one of `accepted_at` / `revoked_at`.
    - **Routes:** `/companies/me/invitations` (+ resend, revoke) and `/companies/me/members` (list,
      change role, remove) for owners (`members.manage`); public `GET /invitations/preview` and
      `POST /invitations/accept`, IP-limited; `GET|PATCH /admin/users` and
      `/admin/companies/{id}/invitations` (+ list, resend, revoke) for admins (`platform.users`).
      `make-admin` and `create-manager` are marked deprecated (OpenAPI `deprecated`); both stay
      for one release.
    - **Invitations:** the response is the same whether or not the email has an account; the email
      links to `{FRONTEND_BASE_URL}/invite/accept?token=…` and lasts `INVITATION_EXPIRE_DAYS` (7).
      Accepting locks the invitation row, creates a verified manager on the company with the
      invited role, and answers 400 `invitation_invalid` for an unknown, expired, revoked or used
      token or a deactivated company, 409 `email_in_use` for an existing account (matched in any
      case). Inviting an email with a live invitation is 409 `invitation_pending`; an expired one is
      replaced. The company name is HTML-escaped in the email.
    - **Last-owner rule** (`app/services/identity/membership.py`): a change that takes away a
      company's last active owner is refused with 409 `last_owner` while the company has other
      active members or a live invitation, or the owner stays on with another role. Applies to an
      owner's role change and removal, every `PATCH /admin/users` change, `make-admin` and `DELETE
      /profile/delete`. It locks the company row first. Inviting, re-sending and accepting lock it
      too (after the invitation row, one order everywhere), and inviting checks the inviter's rights
      again under the lock, so an owner leaving can't go through alongside an invitation being sent
      or accepted. A company that never had an owner (every company after phase 2's migration) is
      unaffected.
    - **Sessions:** any change to an account (role, company role, deactivation, removal, promotion)
      revokes its refresh tokens through one helper, `revoke_sessions`, which the password change and
      reset now use too.
    - **Decided while building:** removing a member deactivates the account and keeps it on the
      company, listed as inactive (an admin can reactivate it); `PATCH /admin/users` switches an
      account to `admin` or `fan` only (a manager comes from an invitation); a lone owner may leave
      an otherwise empty company; the members list includes inactive members.
    - **Tests:** `tests/integration/identity/test_invitations.py` (25: the round trip through the
      captured email, the stored hash, lower-casing, owners inviting owners, no enumeration, single
      use, expiry, revoke, resend, deactivated companies, who may invite, the admin routes, the
      escaped name), `test_team_members.py` (37: members, sessions ending, the last-owner rule on
      every route, the admin search, filters, pagination and changes), `test_team_concurrency.py`
      (4, 5 rounds each: two owners demoting each other, one token accepted twice, the last owner
      leaving while an invitation is accepted, and while one is sent). 19 of 20 mutations of the new
      code fail a test, the three lock removals on repeated runs; the one that doesn't is dropping the company lock in `accept`, because the new user's foreign key
      check already takes a `KEY SHARE` lock on the company row that orders it against the
      last-owner rule's `FOR UPDATE`. The explicit lock stays so the order doesn't depend on that.
    - Verified: 867 unit and 626 integration tests pass, ruff clean, the migration chain goes down to
      base and up again.
    - **Rollout:** after deploying, an admin names one owner per company with `PATCH
      /admin/users/{id}` `{"company_role": "owner"}`, or invites one with `POST
      /admin/companies/{id}/invitations`. Until then no company can invite.
    - **Not done:** the audit log (phase 4); permissions in `/profile/me` and the 403 body (phase 5);
      removing `make-admin` / `create-manager` (next release); the frontend pages (F2, F3,
      `docs/frontend-tasks/rbac-phase-3.md`).

77. **Phase 4 of the RBAC redesign: the audit log** (`plans/rbac-redesign.md` phase 4).
    - **Migration:** `1a6d3f8c2b47` `audit_events` (`database-design.md` §3.24): no foreign keys (the
      log outlives what it points at), a `seq` identity that orders events of one transaction
      (they share `occurred_at`), indexes for one company's log, the whole log and one target.
    - **Writer** (`app/services/shared/audit.py`): `record` adds the event to the caller's session
      and never commits, so it commits with the change or not at all; `diff` keeps the changed fields
      only, as JSON-ready `{"before", "after"}` pairs. `AuditAction` / `AuditTarget` list what's
      recorded (`api-spec.md` §2 `Audit log`).
    - **Recorded:** invitations sent, re-sent, revoked (also an expired one replaced by a new
      invitation) and accepted (the new account is the actor); member role changes and removals;
      admin account changes, one event per kind (deactivated / reactivated, account type, company
      role); `make-admin`, `create-manager` and a manager's or admin's self-delete (a fan's isn't an
      authorization change); company create, update, deactivate, reactivate, delete; ticket type
      price changes; the lottery draw (in the draw's transaction, the queueing user as actor);
      shipping status overrides (platform-wide: an order can hold several companies' products);
      admin ticket create, update, delete. Each is written after every check that can refuse the
      change and only when something changes. The company, ticket type, order and ticket services
      now take the acting user.
    - **Reads:** `GET /admin/audit` (`platform.users`, every event, filter by company) and `GET
      /companies/me/audit` (`audit.read`, owners: their company's, including an admin's changes;
      an admin gets 403 `no_company`). Both paginated, newest first, filterable by action, target
      and actor; a deleted actor has no name.
    - **Tests:** `tests/integration/shared/test_audit_log.py` (20: one event per call site with its
      actor, company and changes; nothing for a refused or unchanged change; the reads' scoping,
      filters, order, pages, the deleted actor), `tests/unit/test_audit.py` (6: `diff`, `record`),
      and the unit tests of the services that now take the actor. 24 of 24 mutations of the new code
      fail a test.
    - **Found while testing:** events of one transaction share `occurred_at`, so their read order
      was arbitrary; the `seq` column fixes it.
    - **Retention (decided 2026-12-09): 90 days.** `AuditService.prune` deletes older events; the
      worker's Beat runs it daily (`app.tasks.maintenance.prune_audit_events`,
      `AUDIT_RETENTION_DAYS` 90, `AUDIT_PRUNE_INTERVAL_SECONDS` 86400). Two tests: an event a day
      past the limit goes, one a day inside stays; the job is scheduled and closes its session.
    - **Append-only is not enforced by the database (decided 2026-12-09).** Nothing in the app
      updates an event or deletes one younger than 90 days. If it's wanted later: a trigger refusing
      `UPDATE` and `TRUNCATE`, and `DELETE` of rows inside the retention window, so the prune job
      still works. It guards against accidents only: the app's database user owns the table and
      could drop the trigger.
    - Verified: 873 unit and 648 integration tests pass, ruff clean, the migration chain goes down to
      base and up again.
    - **Not done:** the audit pages in the frontend (F3, `docs/frontend-tasks/rbac-phase-4.md`);
      permissions in `/profile/me` and the 403 body (phase 5).

78. **Phase 5 of the RBAC redesign: the contract with the frontend** (`plans/rbac-redesign.md`
    phase 5, §3.9). No migration.
    - **`GET /profile/me`** (`MeOut`) adds `company` (`{id, name, role, is_active}`, `null` unless a
      manager with a company) and `permissions` (what the account holds now, in `Permission`'s
      order: all for an admin, the company role's for a manager, none for a fan or a deactivated
      company's manager). `role`, `company_id` and `company_role` stay.
    - **403 body:** a refusal for a missing permission adds `permission`, whether the route gate
      (`ApiHTTPException(..., permission=)`) or a service's `authorize` / `authorize_shared`
      (`ForbiddenError(..., permission=)`) refused; the error handler copies it from either. The
      gate's refusals now carry `code` `forbidden` explicitly (the same value the status gave
      before). `no_company`, `company_inactive`, `fan_only_purchase` and other 403s have none.
    - **Docs:** every gated route's heading in `api-spec.md` (EN and JP) names its permission
      (``🔒 `talent.manage` ``) instead of a role label; the auth legend carries the role →
      permission matrix; `database-design.md` §4's role table is replaced by the same matrix with
      what each permission allows, plus what the account type alone decides. `architecture.md`
      covers the contract and the new-route checklist.
    - **Tests:** `tests/integration/test_api_contract.py` (9: `/profile/me` per role and for a
      deactivated company; the 403 body from the gate, from a service, and its absence on other
      403s); `tests/unit/test_route_permissions.py` adds two checks per spec (EN, JP): each gated
      route's heading names its gate's permission, and the matrix matches `app/authz/roles.py`;
      `test_authz.py` checks the permission on the gate's and `authorize`'s refusals. Mutations of
      the handler, `authorize`, the profile, a heading, a matrix cell and the role table each fail a
      test.
    - Verified: 878 unit and 657 integration tests pass, ruff clean.
    - **The redesign is complete** except two release-gated removals: `users.is_admin` (M7) and the
      deprecated `POST /profile/make-admin` / `POST /profile/create-manager` (both still there in
      1.7.0). The frontend work,
      F0–F5, is handed off in `docs/frontend-tasks/rbac-handoff.md` (detail in `rbac-phase-0.md` …
      `rbac-phase-5.md`) and built on `i-dolly-frontend`'s `feat/rbac-permissions` branch (released in 1.6.0), including the
      optional F5: one console at `/console/*`, the old `/manager/*` and `/admin/*` URLs redirecting.

79. **Payment test gaps closed: the order payment status and PayPal declines** (tests only).
    - `GET /payment/status/order/{id}` (`tests/integration/marketplace/test_payment.py`, 3 new):
      the buyer reads their order's payment after a real mock-gateway checkout (200, `success`, the
      amount with tax), a declined checkout reads `failed`, and another fan gets 404, not 403. Its
      reason for being deferred ("needs a full order chain") no longer held: `Seed` and the cart
      and checkout routes make one in a few lines.
    - PayPal declining the capture (`tests/integration/marketplace/test_paypal_decline.py`, 4 new;
      `events/test_won_ticket_checkout.py`, 1 new), with the response PayPal sends for it: a
      `COMPLETED` order whose capture is `DECLINED`. A direct-sale ticket is cancelled and its seat
      stays free, and the fan can buy again; an order is cancelled with its stock untouched and its
      cart kept; a lottery win stays payable (its seat is the winner's until the deadline) and a
      retry pays; a second capture calls PayPal no more; the payment status route reports
      `failed`. These pin down `finalize_paypal_payment` before `bugs.md` #8 rewrites it.
    - Mutations caught: dropping the `user_id` filter, treating a decline as completed, not
      cancelling a declined direct-sale ticket, cancelling a declined lottery win, emptying the cart
      on a decline.
    - Verified: the full unit and integration suites pass, ruff clean.

80. **Another company's record is refused as `other_company`** (found running the frontend's event
    analytics page against the real backend). `authorize` refused a manager acting on another
    company's (or a platform-owned) resource with `forbidden` plus the `permission` they *hold*, so
    the frontend, which reads `permission` as missing, told an owner "You need the “View the console”
    permission". Now that refusal is 403 `other_company` with no `permission`; `forbidden` +
    `permission` means only a missing permission (`api-spec.md` §0, `rbac-handoff.md` §4).
    - Tests: `test_authz.py` (another company and a platform-owned resource: `other_company`, no
      permission; a missing permission still named), `test_api_contract.py` (the body over HTTP).
      Attaching the permission again, or falling back to `forbidden`, each fails 2 tests.
    - Verified: 879 unit and all integration tests pass, ruff clean.

81. **Analytics pipeline and unpaid-win sweep: the remaining test gaps** (tests only; review of
    items 69 and 71).
    - `tests/integration/test_analytics.py` (8 new): a lottery win paid by mock writes one
      `ticket.paid` marked `lottery`, a declined one writes none, a declined mock order writes no
      `order.confirmed`; the report over HTTP gives each day and sale method in order with the
      win and payment rates (rounded to 4 places); a viewer reads it and a deactivated company's
      manager gets `company_inactive`; an ETL run stops at its batch limit and the next run takes
      the rest; a draw that refuses (entries still open) writes no `lottery.entry_decided`; the
      ETL task closes its session.
    - `tests/integration/events/test_lottery_expiry_sweep.py` (4 new): a run takes the oldest
      deadlines first up to its batch size and the next run takes the rest; a cache failure doesn't
      stop the sweep; one run clears the cached page of every concert it touched; an expired win
      never produces a `ticket.paid` event.
    - Mutations caught (12): an event written on a declined order or win, none written for a mock
      win, the rates' rounding, the days' order, the ETL's batch cap, the draw's window check, the
      task's `close()`, the sweep's ordering and limit, its cache-error guard, and clearing only one
      concert.
    - Verified: 878 unit and 677 integration tests pass, ruff clean.
82. **Money is whole yen** (`plans/integer-yen.md`; fixes `bugs.md` #44 and the "money as `float`"
    code smell).
    - Three migrations, one concern each: `7c2e4a9d1b30` turns `products.price`, `cart.price`,
      `orders_items.price` and `ticket_types.price` into `INTEGER` and `cart.total_price` and
      `orders.total_price` into `BIGINT`, rounding any fractional value half up through `NUMERIC`;
      `8d3f5b0e2c41` adds `orders_items.line_total` (what was charged for the line), backfilled so
      each order's lines add up to its total; `9e4a6c1f3d52` makes `products.price` `NOT NULL` with
      `CHECK (price > 0)`. Run the plan's pre-check on production before deploying.
    - `with_tax` is integer arithmetic (`(amount * 110 + 50) // 100`), identical to the old float
      formula for every price (checked for all prices up to ¥200,000) and to the frontend's.
    - The API takes whole yen only: `price` is `int` (products above 0, ticket types 0 or more, both
      at most `MAX_PRICE_YEN`, ¥10,000,000); `1000.0` is accepted, `1000.5` is a 422. Amounts in
      responses are JSON integers. Order items gain `line_total`; the manager's `company_total` and
      product sales' `line_total` are summed from it.
    - The `round(x, 2)` price comparisons and the audit log's `Decimal` conversion are gone.
    - Tests: `tests/unit/test_money.py` (`with_tax` table shared with the frontend, the equivalence
      check, whole-yen validation, integer JSON); `tests/integration/marketplace/test_integer_yen.py`
      (2 x ¥15 is ¥33 for the order, the payment, the lines, the manager's page, product sales and
      the fan's order; a fractional price is a 422; integer JSON); a migration test (half-up
      rounding, the line backfill, the column types, the downgrade).
    - Mutations caught: summing `price * quantity` again, and accepting a `float` price.
    - Verified: 900 unit and 681 integration tests pass, ruff clean.
83. **The API schema is committed and checked** (phase 3 of the frontend's
    `docs/plans/typescript.md`; the frontend generates its types from it).
    - `openapi.json` at the repo root, written by `make openapi` (`scripts/export_openapi.py`), so an
      API change shows in the PR's diff. The schema holds the version, so a release rewrites it too.
    - The six routes without a `response_model` have one: login (`AccessTokenRead`), refresh and
      change-password (`SessionRenewedRead`), add to cart (`CartRead`), and the two shipping status
      routes (`ShippingStatusRead`). The JSON they return is unchanged. `api-spec.md` wrongly said that
      login returns the refresh token in the body.
    - All schemas inherit `ApiModel`, which marks response fields with a default as required: 27
      response models changed in the schema, and no request model did.
    - Tests: `tests/unit/test_openapi.py` (the file matches the app, every route has a response model,
      every response field is required, request defaults stay optional);
      `tests/integration/test_response_shapes.py` (the exact fields of the six routes).
    - Mutations caught: renaming `line_total` without rewriting the file, dropping a
      `response_model`, turning the `ApiModel` setting off, and a response model on plain `BaseModel`.
    - Verified: 1088 unit and 684 integration tests pass, ruff clean.
    - Limitation: nothing blocks a backend change whose frontend types weren't regenerated. The
      frontend's CI prints a warning when they differ.
84. **Concerts that are over, and a demo that stays current** (`plans/concert-dates.md`; fixes
    `bugs.md` #46 and #47).
    - `Concert.is_open_for_sales`: not cancelled, not completed, not started. Checked by ticket
      checkout, lottery entry, the draw (when it's started and again in the task), paying for a win,
      and the PayPal capture, which fails the payment before any money moves.
    - `complete_past_concerts` (Beat, every 10 minutes): one `UPDATE`, 6 hours after the start.
    - `schedule_demo_shows` (Beat, hourly, off unless `DEMO_AUTO_SCHEDULE`): when a direct-sale
      concert of a seeded company is over, adds a new concert with the same title 5 to 10 weeks ahead.
      The old one isn't touched. An advisory lock keeps two runs from adding it twice.
    - Tests: `test_closed_concerts.py` (21 failed on the old code), `test_complete_past_concerts.py`,
      `test_demo_schedule.py`, which also runs both jobs for every day of a year after each seed script.
      Mutation caught: removing the advisory lock.
    - Verified: 1088 unit and 730 integration tests pass, ruff clean; the frontend's live e2e passes;
      both jobs ran on a real worker. Rehearsed on a copy with the live site's dates: 8 concerts
      completed, 5 new shows, no other table changed.
    - Limitations: cancelling a concert doesn't refund tickets already sold. A lottery nobody draws
      before the concert starts can't be drawn any more, and its entries stay `pending`.
85. **PayPal payments settle on PayPal's own answer** (`plans/paypal-reconciliation.md`; fixes
    `bugs.md` #8 and #30).
    - `PaypalCaptureService`: **claim** (lock, check, reserve the seat or stock, set
      `payment.capture_started_at`, commit), **ask** PayPal with no transaction open, **settle** once.
      It replaces `PaymentService.finalize_paypal_payment`. `PaymentGoods` is what a payment is for:
      a ticket or an order's products.
    - A payment ends only on a definite answer. Without one it stays `pending` and reserved, and
      `reconcile` looks the order up. The webhook calls it, and so does `reconcile_paypal_payments`
      (Beat, every 5 minutes, at most 10 payments, in the worker). A payment PayPal never captured is
      given up after an hour.
    - Cancelling, checking out again and the unpaid-win sweep leave a claimed payment alone
      (409 `payment_in_progress`, or skipped).
    - Checkout checks first, creates the PayPal order without locks, then locks and checks again. The
      request id is the idempotency key plus the amount, so a retry after the cart changed can't get
      the old order back at the old price.
    - Tests: `test_paypal_reconciliation.py` against a fake PayPal that keeps its own books, and
      `test_paypal_crashes.py`, which stops the process at four points and runs random sequences of
      events, then compares both sides. 18 mutations of the service, all caught.
    - Verified: 1,089 unit and 861 integration tests pass, ruff clean; the frontend's mocked
      end-to-end tests pass. **Run against the real PayPal sandbox from a local stack** (2027-01-02,
      `it-test-cases.md` §2): paid, cancelled and declined payments, and both lost-answer cases, which the
      scheduled job settled without charging twice. **Not verified yet**: a real webhook delivery, and the
      job on the deployed worker.
    - Limitations: no refunds. Money taken for a payment that had already ended is logged as an error
      with its capture id, for someone to refund by hand. The worker runs one task at a time from one queue, so
      a long backlog of emails delays the job: more than 1,500 queued emails held it up for 8 minutes locally. The
      payment only stays `pending` longer.
86. **A big lottery draw is no longer slow** (fixes `bugs.md` #24).
    - `draw_lottery` looks a fan's rank up in a dict, and groups the entries by campaign and rank before
      the rounds. Before, it searched every preference for each entry, and every entry for each round.
    - Fans who have already won are left out when a round is drawn, not when the groups are made. An
      entry without a ranking still stops the draw, before anything is saved.
    - Tests: `TestDrawCost` counts how many rows are read instead of measuring time, and
      `TestDrawOutcome` checks who wins. On mock rows, 1,600 fans and 3 tiers took 3.0 s and now take
      0.4 s.

## 5. Deliberately deferred — next phase, not forgotten

- ~~**Group/idol CRUD success-path integration coverage**~~ — **DONE**:
  `tests/integration/talent/test_idol_group_management.py` covers an owning manager's and an
  admin's create/update/soft-delete/reactivate/image upload over real HTTP, cross-company 403s,
  and reference validation (group in another company, deactivated group, unknown color).
- ~~**`/payment/status/order/{id}`'s found-case**~~ — **DONE** (§4 item 79): the buyer reads their
  order's payment (200, a success and a declined one), and another fan gets 404, which proves the
  query's `user_id` filter.
- ~~**Unit tests for the checkout concurrency/locking paths**~~ — **PARTLY DONE**, and as real
  integration tests against a live Postgres rather than unit tests, which is the stronger form of
  proof for this specific category of bug (see item 1's regression writeup in §4 — the bug was
  invisible to inspection and only surfaced under genuine concurrent transactions).
  `order_service.checkout` and `lottery_draw_service.draw_lottery` (item 8) are now covered —
  `tests/integration/marketplace/test_orders_concurrency.py`,
  `tests/integration/events/test_lottery_concurrency.py`, and `ticket_service.checkout_ticket`
  in `tests/integration/events/test_ticket_checkout_concurrency.py` (last seat sold once, a
  double submit, two tiers of one concert at once, and the same idempotency key twice), and
  `ticket_service.checkout_won_ticket` in `tests/integration/events/test_won_ticket_checkout.py`
  (a winner double-submitting payment pays once, the same idempotency key twice, and concurrent
  attempts past the deadline release the seat exactly once).
- **Payment failure handling** — **PARTLY DONE** (§4 item 79). The mock gateway's decline path
  (`simulate_succ=false`) has always worked and is tested. PayPal declining the capture, in its
  response or with an HTTP error (422 `INSTRUMENT_DECLINED`, item 85), is integration-tested over
  HTTP + Postgres for a direct-sale ticket, an order and a lottery win. An order declined by the real
  sandbox (simulated with PayPal's `PayPal-Mock-Response` header) was checked by hand on 2027-01-02.
- ~~**The direct/"reservation" (non-lottery) checkout flow**~~ — **DONE**:
  `TicketService.checkout_ticket` (`POST /tickets/checkout`) is the real direct-sale purchase
  path — checks `ticket_types.sale_method == 'direct'`, an open `DirectSaleCampaign` window,
  remaining stock, and the same one-live-ticket-per-concert/unresolved-lottery-standing gates the
  lottery path uses, then locks and pays the same way `checkout_won_ticket` does. `add_ticket`
  (admin-only manual issue, `POST /tickets/add`) remains a separate stopgap; the lottery draw
  inserts its own tickets and doesn't go through it.
- ~~**The draw job's actual runtime**~~ — **DONE**: manager-triggered, not a Celery Beat
  schedule. The trigger endpoint enqueues a Celery task that runs the draw (§8).
- ~~**No sweep job for expired unpaid lottery-won tickets**~~ — **DONE** (§4 item 69). Designed in `database-design.md`
  §5.2's sequence diagram, not built; the one place this is even lazily discovered today
  (`PaymentService.finalize_paypal_payment`) only covers one narrow path to it. Full writeup,
  including why it's explicitly out of scope for the new checkout/lottery-draw concurrency tests:
  §8's "Known limitation" note.
- **UI messaging** for "you can't apply to this lottery because you haven't ranked that tier yet"
  — the application is correctly rejected server-side; there's no client-facing nudge designed.
- **`idols.real_name`** — deliberately left unmodeled.
- ~~**ETL / data pipeline**~~ — **DONE** as designed below (§4 item 71). The project brief's other major goal alongside architecture, not
  started at the time. Natural source events (ticket purchases, lottery entries + draw outcomes, payment
  webhooks, shipment status changes) should probably feed an outbox/event table
  (`domain_events`: type, payload, occurred_at, processed flag) written in the same transaction
  as the business write, rather than a future job scraping OLTP tables or polling `updated_at`.
  Candidate downstream shape: periodic transform into analytics-friendly fact tables
  (`fact_sales_by_concert`, `fact_lottery_conversion`, `fact_fan_activity`) in either a separate
  schema in the same Postgres instance or a real warehouse if scope grows. Don't design the fact
  tables before the OLTP shape settles further — with `lottery_entries.source_order_item_id`
  removed (`database-design.md` §3.13), a lottery entry no longer carries purchase context, which
  is worth resolving before this gets built, not after.
- **Product "personality"** — the brief's third goal (tone of copy, idol/fandom-specific
  flourishes, branding on `/docs`, error messages, email templates). `idol_colors`' pastel palette
  is one seed of it; the other is the FAQ assistant's tone ("cheerful, whimsical and cute", with
  facts stated exactly), chosen by the developer in `faq_answer_service.SYSTEM_PROMPT`. Nothing
  else is designed. Don't invent details speculatively —
  flag it in the next planning conversation.
- **`schema.sql`** — cited throughout `database-design.md` as if it exists; it doesn't (§1 above).
  Either generate one from the live migrations/models, or stop citing it and treat the migrations
  themselves as the reference DDL.
- **Every product must be owned (have an `album_details` or `merch_details` row) — proposed, not
  designed.** Today an ownerless product is a fully legitimate state (`database-design.md`
  §3.15/§6) — nothing enforces or flags it, which is what let item 14's bug exist. Making
  ownership *required* is a policy change, not a bug fix, and collides with product creation being
  deliberately two-step (a bare `Product` first, an ownership row after) — enforcing it at
  creation needs either an atomic creation flow or a `DEFERRABLE` constraint checked at commit.
  Softer alternatives: a `products.status` (`draft`/`published`) gate, or a periodic audit query
  with no DB-level enforcement. Also undecided: does this apply to every product, or should some
  merch stay intentionally ownerless? **Partly answered by item 73:** ownerless stays legitimate
  but belongs to the platform (admin-managed only), and managers can no longer create one. Whether
  every product must have an owner is still open.

## 6. Suggested next steps, in order

1. ~~A real `alembic upgrade head` + endpoint smoke test against live Postgres/Redis~~ — **DONE**:
   deployed on Render + Supabase, and CI runs migrations + the full suite against Postgres (§3).
2. ~~Fix the checkout/ticket-inventory race before building the draw job or direct purchase flow
   on top of it~~ — **DONE**, see §4 item 1.
3. ~~Build the draw job (§5/§8), with its concurrency guard designed in from the start~~ —
   **DONE**, see §8.
4. ~~Fill in the missing *primary* fan-only-purchase check at the service layer~~ — **FIXED**.
   `cart_service.add_to_cart`, `order_service.checkout` and `ticket_service.checkout_ticket` each
   check the buyer's `role == "fan"` before doing anything else, raising `FanOnlyPurchaseError`
   (the existing DB-trigger-backstop exception, reused rather than adding a new one).
   `lottery_entry_service.apply_to_lottery`/`apply_to_lotteries` make the same check but raise
   `ForbiddenError`, and `ticket_service.add_ticket` (admin manual issue) checks the *recipient*
   is a fan and raises `ForbiddenError`.

## 7. PayPal gateway integration — implemented, partially verified

**The core problem the mock gateway's design didn't solve**: it resolves success/failure
synchronously via a `simulate_succ` flag. PayPal can't work that way — it's an async three-step
handoff (create order → buyer approves → server captures) plus a webhook that can arrive before,
after, or instead of the capture call, possibly more than once. Solved in `PaypalCaptureService`
(§4 item 85): the capture endpoint, the webhook and a scheduled job all go through the same claim →
ask → settle steps. Re-running them against an already-resolved payment is a no-op: the payment's own
state is the idempotency mechanism, not a separate event-id table.

**What shipped**:
1. `app/config/settings.py`: `PAYPAL_CLIENT_ID`/`SECRET`, `PAYPAL_MODE`, `PAYPAL_WEBHOOK_ID`.
   No new dependency beyond `httpx`.
2. `app/utils/paypal_client.py`: `get_access_token()` (OAuth2 client-credentials, cached
   in-process), `create_order()`, `capture_order()`, `get_order()`, `verify_webhook_signature()` (posts back to
   PayPal's own verify-webhook-signature endpoint rather than reimplementing cert-chain
   verification), `extract_approval_url()`.
3. Migrations add `'paypal'` to `payment_gateway_enum` and `payment.pg_approval_url`.
4. `PaymentGateway.paypal` and `PaymentResponse.pg_approval_url` in the schema.
5. `order_service.checkout()`/`ticket_service.checkout_ticket()`'s `paypal` branch calls
   `create_order()` with no locks held, then creates the Order/Ticket row pending and stores
   `pg_order_id`/`pg_approval_url` — no stock decrement yet. The capture reserves stock/capacity
   and commits *before* calling `capture_order()` (an irreversible external side effect — checking
   after would let PayPal take a buyer's money for an order that turns out unfulfillable).
   Two endpoints: `POST /payment/paypal/capture/{pg_order_id}` (fast path, authenticated) and
   `POST /payment/paypal/webhook` (reconciliation, signature-verified, no auth). The frontend is
   fully built: `PaypalReturnPage.vue` reads the token off the query string, calls the capture
   endpoint, and renders a real confirmation UI; `PaypalCancelPage.vue` handles the cancel
   redirect. See `docs/api-spec.md` §6 for the full frontend-facing sequence.

**Deviation from the original plan**: a planned `processed_webhook_events` table (idempotency
keyed on PayPal's event id) was dropped — claiming and settling under the payment's row lock is
idempotent regardless of which caller reaches it first or how many times the webhook re-delivers,
with no second table to maintain.

**Verified**: a real PayPal Sandbox ticket checkout end-to-end (create order → approve → capture
→ `Payment`/`Ticket` flip to success/paid), confirmed both locally and against the deployed
Render app (so `PAYPAL_MODE`/`FRONTEND_BASE_URL`/CORS are wired correctly there too).
~~The order-flow (marketplace) checkout hasn't been run end-to-end against real PayPal~~ —
**DONE**: run against real PayPal Sandbox the same way as the ticket flow, same
create-order → approve → capture → `Payment`/`Order` success sequence. Both runs predate item 85. The
rewritten capture was run against the sandbox on 2027-01-02, from a local stack only.

**Not yet verified — known limitations**:
- The webhook path has never received a real or simulated delivery — both a real ngrok tunnel and
  PayPal's own simulator show zero incoming requests, which matches a known PayPal pattern of
  silently dropping delivery to tunnel-flagged domains rather than a confirmed bug in the handler.
  Try `cloudflared` instead of ngrok before assuming the handler code is at fault.
- No sweep for abandoned PayPal checkouts — a `pending` order/ticket that's never approved or
  cancelled stays `pending` indefinitely. No stock is incorrectly held (it was never decremented),
  but the row lingers. Whether this needs an expiry job is still open.

## 8. Manager-triggered lottery draw job — implemented

`PUT /concerts/lottery-draw/{id}` (`app/router/events/concert.py`) enqueues
`app.tasks.lottery.draw_lottery` (`app/tasks/lottery.py`, registered in `celery_app`'s `include`
list), which calls `LotteryDrawService.draw_lottery` (`app/services/events/lottery_draw_service.py`).

**Runtime: a company manager (or admin) triggers the draw via an HTTP action**, scoped to their
own company's concerts — not a Celery Beat cron on `lottery_campaigns.draw_at`. This extends the
same RBAC/company-scoping story the rest of the project uses, and gives an accountable human
action for something that reserves inventory, rather than an unattended scheduled job. `draw_at`
stays on the schema as the fan-facing ETA — it doesn't have to be the instant the draw actually
runs.

**The trigger endpoint enqueues a Celery task rather than running the algorithm inline** — the
draw touches every campaign/entry/preference/ticket_type row for a concert, which doesn't belong
in a request/response cycle. The router stays synchronous and small: check the concert exists and
the manager's company scope, send the `lottery_draw_triggered` notification, dispatch the task,
return `200` with a "scheduled" message. The "is there an open campaign whose entries have closed"
checks run inside the task, so their failures surface as `lottery_draw_failed`, not as an HTTP
error. The task opens its own DB session
via `app.db.session.session()` (not FastAPI's request-scoped `get_db`) and calls straight into
the draw algorithm. Trigger granularity is per concert, not per campaign — `database-design.md`
§5.2's rank cascade needs every tier's campaign for one concert drawn together, or a fan's
"at most one ticket per concert" guarantee breaks.

**RBAC**: `authorize(current_user, Permission.lottery_draw, concert.company_id)`, checked when the
draw is requested and again when the task runs, since concerts carry `company_id` directly.

**Concurrency guard**: `with_for_update()` on every target `ticket_types` row for the concert, the
`lottery_campaigns` rows under them, and their `pending` `lottery_entries`. No explicit lock
ordering — safe today only because every lock in one draw is scoped to that one concert's own
rows, so two concurrent draws can't partially overlap in a way that deadlocks; worth an explicit
order if that scoping assumption ever changes. Only `status='open'` campaigns are eligible, which
makes the endpoint self-idempotent — a double-click or a race between two managers finds nothing
open on the second call.

**Algorithm** (maps to `database-design.md` §5.2's sequence diagram): reject if any target
campaign's entries haven't closed; then for `rank = 1, 2, 3, ...`, gather every tier's `pending`
entries ranked at this rank by users who haven't already won elsewhere in this concert this run,
sample winners up to each tier's remaining capacity, mark them `won` + insert a
`Ticket(status='pending_payment')` + increment `sold_quantity`; after the last rank, every
still-`pending` entry becomes `lost`; flip processed campaigns to `drawn`; one commit at the end.

**Randomness**: `secrets.SystemRandom().sample(candidates, k)`, not the default `random` module or
`ORDER BY random()`. The business rule (no purchase multiplier, every fan gets exactly one shot)
already fixes the method as uniform sampling — what's worth getting right is the source:
`random`'s Mersenne-Twister PRNG is statistically uniform but not cryptographically secure,
`secrets.SystemRandom()` is OS-CSPRNG-backed and a drop-in replacement. Sampling runs in Python,
not SQL, since the cross-rank/cross-tier exclusion bookkeeping is inherently procedural.

**Notifications**: `draw_lottery` writes `lottery_result` (every winner and loser) and, for
winners only, `lottery_payment_reminder` (fired once at draw time, not on a later schedule)
inside the same transaction as the draw itself — cheap same-database inserts, so coupling them to
the draw's commit costs nothing and buys atomicity. Win and loss are **in-app notifications only —
no email**: `draw_lottery` used to also dispatch a `LOTTERY_WON`/`LOTTERY_LOST` email per entry via
`celery_app.send_task`, but that was removed so testing the lottery flow against real seed-fan
email addresses (Resend, not the local dev short-circuit) doesn't spam a real inbox on every draw;
the templates themselves are gone from `EmailTemplate` too, not just unwired. Email still fires for
`lottery_payment_confirmation` once a won ticket is actually paid for
(`PaymentService.finalize_paypal_payment`) — payment success and ticket confirmation stay the
email-worthy events, per-draw win/loss doesn't. A reproducible/auditable draw (logging a seed +
candidate snapshot per rank) was considered and intentionally not built — nothing in this
project's scope models a dispute process.

A separate `lottery_draw_triggered` notification fires earlier and outside this transaction
entirely — from the router, at the moment the manager/admin presses draw
(`ConcertService.notify_managers_of_draw_trigger`, §2's Notifications bullet), before the Celery
task above even runs. It tells every manager at the company a draw is now in flight.

If the task itself then raises — the entries-not-closed-yet check, a closed-campaign race from a
double-click, a real bug — `draw_lottery_task` (`app/tasks/lottery.py`) catches it, rolls back,
looks the concert back up (the local `Concert` object from inside `draw_lottery` is gone once it
raised), and calls `ConcertService.notify_managers_of_draw_failure` for a `lottery_draw_failed`
notification to the same audience, before re-raising the original exception unchanged — so the
failure notification and Celery's own `FAILURE` task state both still happen, neither replaces the
other. On the happy path, `draw_lottery_task` also calls
`ConcertService.notify_managers_of_draw_completion` (`lottery_draw_completed`) after the draw's
commit, as a best-effort step (item 57) — so a manager who wasn't watching the concert's edit page when the draw finished has a
persistent record it actually completed, not just that it started or failed. All three manager
notifications (`lottery_draw_triggered`/`lottery_draw_failed`/`lottery_draw_completed`) carry
`concert_id` only — no per-winner detail — the actual outcome is
`GET /lottery_entries/concert/{concert_id}/results` (`api-spec.md` §Lottery Entries), a
manager-facing endpoint returning every decided entry with the winner's email and their ticket's
payment status/deadline.

`draw_lottery_task`'s Celery return value is also `.model_dump(mode="json")`-serialized rather than
a raw `LotteryResult` — the model wasn't JSON-serializable, so Celery's kombu encoder raised and
recorded the task as `FAILURE` even when the draw itself had already committed successfully; caught
from a real worker log, reproduced by calling the task directly and encoding its return value with
`kombu.utils.json.dumps`, fixed, and re-verified the same way. Separately, `LotteryEntry.drawn_at`
— a real column, exposed in `LotteryEntryRead` and used by the results endpoint above — was never
actually set by `draw_lottery` (only `LotteryCampaign.draw_at` was); found while building that
endpoint, fixed by setting `entry.drawn_at`/`candidate.drawn_at` alongside each status change.

**Placement**: `app/services/events/lottery_draw_service.py`, not folded into
`lottery_campaign_service.py` — the draw is a meaningfully different concern (touching
`LotteryCampaign`/`LotteryEntry`/`LotteryPreference`/`TicketType`/`Ticket`) from plain campaign
CRUD.

**Open question**: should the endpoint gate only on entries being closed (manager has full
discretion on timing), or also require `now() >= draw_at` (trigger becomes "confirm," not full
discretion)? Leaning toward the former; changes what `draw_at` means in the schema's story, so
not decided speculatively here.

**Verification**: implemented and unit/integration-tested; the concurrency guard specifically
(the `with_for_update()` locking described above) is now confirmed against a real live Postgres —
`tests/integration/events/test_lottery_concurrency.py` races two concurrent `draw_lottery` calls
for the same concert and confirms exactly one wins, the loser correctly finds no open campaign
left, and `sold_quantity`/ticket/won-entry counts stay consistent (§4 item 1's regression writeup
has the full context — that same test-writing pass is what caught a real oversell bug elsewhere in
checkout). Still open: a full multi-fan draw (more than the 3 candidates per tier that race test
seeds) hasn't been exercised against a live Postgres.

**Known limitation — no sweep job for expired unpaid tickets** (resolved: §4 item 69) (`database-design.md` §5.2's
sequence diagram, "Sweep job for expired unpaid tickets"): a fan who wins the lottery but never
pays before `tickets.payment_deadline_at` should have that slot released
(`tickets.status='expired'`, `ticket_types.sold_quantity -= 1`, optionally re-drawn from the lost
pool) so it doesn't sit held forever. The only place this is even checked today is
`PaymentService.finalize_paypal_payment`'s lazy discovery (its own comment: "no sweep job exists
yet ... so this is the one place that does it") — which only fires if someone happens to hit that
specific PayPal-finalize path for that exact ticket; nothing else ever reads
`payment_deadline_at`. Not built, not scheduled anywhere — see §5's deferred list. **Excluded from
the concurrency tests added alongside item 1's fix** (`test_orders_concurrency.py`,
`test_lottery_concurrency.py`): those race `order_service.checkout` and `draw_lottery`, both real
code paths — a sweep job that doesn't exist yet has nothing to race.

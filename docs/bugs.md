# Bugs / code smells — audit backlog

English | [日本語](bugs_JP.md)

Findings from a static read-through (2026-09-24) of auth, checkout/payment, ticketing, lottery,
cache and storage code. **Not reproduced against a live app or test run** — each item is traced in
the code, not observed at runtime. Tick items off (or move them into `project_status.md` §4) as
they're fixed.

Every open item was re-read against the code on 2026-11-13 (again static, not run): all of them
still hold. That pass corrected line references, added the **Review** notes below, and added
#30–#32.

## 🔴 Critical

- [x] **1. Duplicate `shipping_status` rows per order** — FIXED (see `project_status.md` §4
  item 43; migration `a9d3f5b7c1e2`, since applied against Postgres in the integration suite and CI). `OrderService.checkout`
  (`order_service.py:98`) now inserts one, but `PaymentService.create_payment`
  (`payment_service.py:54`) already did, and `finalize_paypal_payment` (line 210) adds another.
  No `UNIQUE(order_id)`; `Order.shippingstatus` is `uselist=False`, so which row loads is
  arbitrary — a declined order can read as `pending` and be shipped. `project_status.md` item 43's
  premise ("nothing inserted a shipping_status row") is wrong. Fix + add a unique constraint.
- [x] **2. Deleting a product deletes order history.** `order_items.product_id` is
  `ON DELETE CASCADE` (`models/marketplace/order.py:34`) and `delete_product` hard-deletes
  (`product_service.py:201`). Any manager can do this to ownerless merch. Same class as item 17.
  **FIXED** (`project_status.md` §4 item 51): products are soft-deleted through a new
  `products.is_active` flag, and `orders_items.product_id` is `ON DELETE RESTRICT`, so the
  database refuses to drop a product that has been ordered. The same hole through categories is
  closed too: `products.category_id` is `RESTRICT` and `delete_category` refuses a category that
  still has products. Follow-up: #33.
- [x] **3. Cart IDOR.** **FIXED**: the query now also filters by `Cart.user_id`. `CartService.remove_cart` (`cart_service.py:51`) filters only by
  `Cart.id`; `user_id` is accepted but unused — any user can delete anyone's cart row.
- [x] **4. Lottery apply ignores entry window and campaign status.** `_stage_entry`
  (`lottery_entry_service.py:31`) never checks `entry_start_at`/`entry_end_at`/`status == open`;
  no trigger does either. A post-draw entry stays `pending` forever and then blocks direct-sale
  purchase for that concert via `_unresolved_lottery_entry`.
  **FIXED in the service**: `_stage_entry` loads the campaign `FOR SHARE` and rejects applies unless
  `status == open` and now is inside the entry window. The share lock serializes an apply against
  the draw's `FOR UPDATE`; `tests/integration/events/test_lottery_apply_window.py` races the two
  against real Postgres (and fails if the lock is removed). Still open: no DB trigger backstop, and
  any entries already stuck as `pending` on a non-open campaign need a one-off cleanup.
- [x] **5. Editing preferences breaks the concert's draw.** `set_preferences`/`clear_my_preferences`
  work even with pending entries; the draw's `next(p for p in preferences ...)`
  (`lottery_draw_service.py:55`) then raises `StopIteration` and aborts for everyone. Also allows
  re-ranking after entries close.
  **FIXED**: `set_preferences`/`clear_my_preferences` run `_check_ranking_change_allowed`. Campaigns
  of the current and new tiers are loaded `FOR SHARE`; any closed/drawn campaign rejects the change;
  every newly ranked tier needs an open campaign whose window has started (fans rank through an
  existing campaign); removing a tier with a pending entry is rejected.
  `tests/integration/events/test_lottery_preference_guard.py` covers it against real Postgres,
  including a race against the draw's lock (fails if the lock is removed).
- [x] **6. Same fan can win twice in one tier.** With `max_entries_per_user > 1`,
  `sample(candidates, ...)` can pick two entries of one user (`won_user_ids` is only checked when
  building candidates) → `trg_tickets_one_per_concert` fails the whole commit.
  **MITIGATED**: the field was removed from `LotteryCampaignCreate`/`Update`, so it stays at the
  DB default of 1. The draw itself still doesn't dedupe by user; fix that before exposing the field
  again. Any rows already set above 1 are unchanged; check with
  `SELECT id FROM lottery_campaigns WHERE max_entries_per_user > 1`.
- [x] **7. IP rate limits spoofable.** `ProxyHeadersMiddleware(trusted_hosts="*")` (`main.py:70`)
  makes uvicorn 0.38 take the *leftmost* `X-Forwarded-For` hop, which the client controls
  (Render appends, doesn't strip). Rotating the header bypasses login/register limits.
  **Fix planned:** `docs/plans/rate-limit-client-ip.md`.
  **Review:** closer to High than Critical — it defeats the login/register limits but exposes no
  data by itself.
  **FIXED** (`project_status.md` §4 item 49): `ProxyHeadersMiddleware` is gone;
  `rate_limit.client_ip()` reads the entry `TRUSTED_PROXY_HOPS` from the right of
  `X-Forwarded-For`, and login and forgot-password also have a per-email limit. On Render
  `TRUSTED_PROXY_HOPS=3` (measured 2026-11-14: visitor, Cloudflare, Render's proxy), and 12
  logins with a rotating fake header returned 429 from the 11th on.
- [ ] **8. PayPal capture under row locks, no reconciliation.** `finalize_paypal_payment` calls
  `capture_order` (network, 10s timeout) while holding `FOR UPDATE` on payment/ticket_type/products
  (`payment_service.py:153`, `:182`). If PayPal captures but the response times out or our commit
  fails → charged, DB `pending`. The webhook re-calls `capture_order` → 422 already captured →
  500 → retried for 3 days, never resolves. Webhook should apply the event, not re-capture.
  Design it together with #30 and #32 (same function, same PayPal calls).
  **Plan:** `plans/paypal-reconciliation.md` (proposed 2027-01-02).
  Also covers the rest of #36: `capture_order` and `verify_webhook_signature` let `httpx` errors
  escape as a bare 500. Not a simple 502 like checkout: a capture that times out may have
  charged the fan, and `ORDER_NOT_APPROVED` / `ORDER_ALREADY_CAPTURED` need their own handling,
  so the answer depends on reconciling with PayPal.
  Also settles captures left pending by #32: the payment stays `pending` with its capture id, and
  a later capture call or webhook re-captures and gets `ORDER_ALREADY_CAPTURED` today. The webhook
  should apply `PAYMENT.CAPTURE.COMPLETED` / `DENIED` instead.

## 🟠 High

- [x] **9. `async def` routes doing sync work.** All 161 async handlers call sync SQLAlchemy,
  bcrypt, PayPal httpx and boto3 → block the event loop. Plain `def` routes would use the threadpool.
  **HANDLERS FIXED**: every route handler (163 today) is `def` (`architecture.md` §2). The 6 that
  awaited something were converted too: `storage.save()` is now sync, and the webhook reads its
  body in an async dependency. Verified via TestClient that uploads and the webhook run in the
  threadpool. S3 uploads now read at most MAX+1 bytes (fixes the whole-file-in-memory smell below).
  - ~~Set `pool_size`/`max_overflow` explicitly in `app/db/session.py`~~ — done (5 + 5, 10s timeout)
- [x] **10. `DEBUG` defaults to `True`** (`settings.py`), contradicting `deployment.md` and the
  `email_sender.py` comment. An env missing `DEBUG` prints reset tokens to logs and sends no email.
  **FIXED**: `DEBUG` now defaults to `False`, matching `deployment.md`.
- [x] **11. Redis outage → 500s.** `CacheService` has no `RedisError` handling. Invalidation runs
  after commit, so checkout/payment 500 on an order that actually succeeded.
  **Fix planned:** `docs/plans/redis-outage.md` (fail-open reads, best-effort invalidation and
  email dispatch, client timeouts).
  **FIXED** (`project_status.md` §4 item 56): cache reads fall back to Postgres, cache clears after
  a commit are logged and skipped, transactional emails are best-effort, the lottery draw answers
  503 when it can't be queued, and Redis calls time out after 1 s (one retry, about 2 s at worst).
- [x] **12. Abandoned direct-sale PayPal ticket locks the fan out.** `pending_payment` counts as
  live (`ticket_service.py:54`) but direct tickets have no deadline/sweep.
  **FIXED without a sweep** (`project_status.md` §4 item 55): the fan's next `checkout_ticket` for
  the same concert cancels their own pending direct-sale PayPal checkout, and the new
  `POST /payment/paypal/cancel/{pg_order_id}` cancels it when they back out on PayPal. A pending
  direct-sale ticket holds no seat, so nothing else needs one.
- [x] **13. Resale cap counts cancelled/declined orders** (`order_service.py`, no status
  filter). ~~Computed before the lock (concurrent checkouts can both pass)~~ — **race FIXED**:
  `checkout` now runs the cap check after the `FOR UPDATE` on the cart's products, and
  `fn_enforce_resale_cap` takes a `pg_advisory_xact_lock` on (buyer, product) before its sum
  (migration `d4a7c9e2f1b5`), so the trigger holds on its own too. Race-tested in
  `tests/integration/marketplace/test_resale_cap_concurrency.py`. The status-filter half is still
  open. Abandoned PayPal
  checkouts make this worse: each one leaves a `pending` order that counts toward the cap forever
  (#27), so a fan can hit `ResaleCapExceededError` without owning a unit. Count only `confirmed`
  orders.
  **OUT OF SCOPE**: the user-cancel path (`cancel_placed_order`) isn't used by the frontend; not in
  current scope. Note that declined mock payments (`payment_service.py:34`) and abandoned PayPal
  orders (#27) still count toward the cap without that endpoint.
  **Review:** the fix is wider than a service filter. `fn_enforce_resale_cap` sums every order
  with no status filter either, so it needs its own migration. And once only `confirmed` orders
  count, a fan can open several `pending` PayPal orders that each pass the cap and capture them
  all — `finalize_paypal_payment` has to re-check the cap before capturing.
  **FIXED** (`project_status.md` §4 item 58): the cap counts every order except cancelled ones, in
  `OrderService._units_already_ordered` and in `fn_enforce_resale_cap` (migration `e8b4d6f0a2c5`).
  Pending orders still count, so a pending PayPal order reserves its units and no capture-time
  re-check is needed; a fan's own stale pending PayPal orders are cancelled at their next
  checkout, before the cap check.
- [x] **14. `cancel_placed_order` doesn't restock, refund, or bust the product cache.**
  **OUT OF SCOPE**: the frontend doesn't use this endpoint; not in current scope.
  **Review:** the route is still live. `PATCH /order/cancel/{order_id}` (`router/marketplace/order.py:80`)
  has no rate limit and lets a fan cancel their own paid, unshipped order with no refund or
  restock. Remove or disable the route until the service is finished.
  **MITIGATED** (`project_status.md` §4 item 50): the route is no longer registered, so nothing
  can call the function. The function itself is unchanged; finish it (refund, restock, cache)
  before registering a route for it again.
- [x] **15. Cart price drift.** Re-adding an item updates `total_price` from the current price but
  leaves `Cart.price` stale (`cart_service.py` add_to_cart); checkout uses `total_price` for the
  order total and `price` for line items → they don't reconcile.
  **FIXED**: re-adding an item reprices the row (`price` and `total_price` both from the current price).
- [x] **16. Emails dispatched before commit** in `checkout_ticket` / `checkout_won_ticket`.
  **FIXED**: both checkouts send the confirmation email only after `commit_or_raise`; unit tests check the order
  and that a failed commit sends nothing (they fail against the old code).
- [x] **17. Webhook `KeyError`** on `resource.supplementary_data.related_ids.order_id` for any
  event type lacking it → 500 → PayPal retries.
  **FIXED**: `paypal_client.order_id_from_webhook` reads the order id from `CHECKOUT.ORDER.*` (`resource.id`)
  or `PAYMENT.CAPTURE.*` (`supplementary_data`) events; anything else gets a 200 and is ignored.
  What happens after an order id is found is unchanged (#8).
- [x] **26. Unpaid PayPal orders can be shipped.** The PayPal path creates the order's
  `shipping_status` row as `pending` before payment (`payment_service.py:51`), and `ship_order`
  checks only the shipping status, not `order.status` (`order_service.py:202`). An abandoned or
  not-yet-captured order shows up on the manager orders page and can be marked shipped. Require
  `order.status == confirmed` in `ship_order`.
  **Review:** no longer deferred — the guard doesn't depend on #12 or #27 (one check plus a test).
  `update_shipping_status` (`order_service.py:164`) needs the same check.
  **FIXED** (`project_status.md` §4 item 50): `ship_order` rejects any order that isn't
  `confirmed` with `400 order_not_paid`, and so does the admin `update_shipping_status` for every
  target status except `cancelled`.
- [ ] **30. PayPal `create_order` runs under row locks.** Same class as #8, at checkout rather than
  capture. `OrderService.checkout` locks the cart's products `FOR UPDATE` (`order_service.py:69`)
  and `checkout_ticket` locks the user and the ticket type (`ticket_service.py:91`, `:99`); both
  then call `create_order` (network, 10s timeout) through `create_payment` /
  `create_ticket_payment` (`payment_service.py:46`, `:94`) before committing. A slow PayPal call
  blocks every other checkout of that product or tier. Found in the 2026-11-13 review.
- [x] **28. `GET /shipping_addresses/fetch_byid/{id}` always 500s, and has no ownership check.**
  The route (`app/router/marketplace/shipping.py:30`) has no `get_current_user` dependency but its
  limiter uses `user_key`, which reads `request.state.user` → `AttributeError` (the limiter only
  catches `RedisError`) → 500 on every call. Confirmed with `TestClient` (2026-09-29). Behind that,
  `ShippingService.get_address_by_id` filters only by id, so once the 500 is fixed it becomes an
  IDOR on other users' addresses. Fix: add `get_current_user` and filter by `user_id`, like the
  sibling `update`/`delete` routes.
  **FIXED** (`project_status.md` §4 item 47): the route now requires login and filters by owner.
  The sibling `update`/`delete` queries had the same hole (`user_id==user_id`, always true) and
  were fixed with it.

## 🟡 Medium

- [x] **18.** `change_password_process` doesn't revoke refresh tokens (reset does).
  **Review:** low impact today — `create_tokens` already revokes every other token at login, so
  the only live token at that point is the one in use. It matters when that token is the stolen one.
  **FIXED** (`project_status.md` §4 item 54): the change revokes every refresh token, and
  `PUT /profile/change-password` then issues the caller a fresh session (new refresh cookie and
  access token in the response), so a stolen copy dies and the user stays logged in.
- [x] **19.** Password-reset JWTs are reusable until expiry (no `jti` / password-hash binding).
  **FIXED** (`project_status.md` §4 item 54): the reset token carries a fingerprint of the
  password hash it was issued against, and `set-password` rejects it once the hash has changed.
  A link works once, and dies early if the password changes another way. No migration.
- [x] **20.** Refresh tokens stored plaintext; every login revokes all other sessions
  (`auth_service.py` `create_tokens`).
  **Review:** only the plaintext storage is a defect. One session per user is the documented
  design (see the comment in `create_tokens`).
  **FIXED** (`project_status.md` §4 item 64): the table stores the token's SHA-256
  (`refresh_tokens.token_hash`, unique index); existing rows were hashed in place, so nobody was
  logged out. One session per user is unchanged.
- [x] **21.** `get_current_user`: `uuid.UUID(payload.get("sub"))` 500s on missing `sub`; unknown
  user returns 404 instead of 401.
  **FIXED**: a missing or malformed `sub` and an unknown user all return 401 (`None` for
  `get_current_user_optional`).
- [x] **22.** Rate limiter `INCR` + `EXPIRE` aren't atomic (crash between → key never expires);
  `user_key` implicitly depends on `get_current_user` running first.
  **Half fixed**: the counter is created with its TTL and incremented in one `MULTI` transaction
  (`SET key 0 EX window NX` + `INCR`), so it can't exist without an expiry. The `user_key`
  ordering dependency is still open.
  **FIXED** (`project_status.md` §4 item 52): `rate_limit()` makes a `user_key` limiter depend on
  `get_current_user`, and a `user_or_ip_key` limiter on `get_current_user_optional`, so the order
  of a route's dependencies no longer matters. Listed the wrong way round, `user_key` used to 500
  and `user_or_ip_key` put signed-in users in the guests' IP bucket.
- [x] **23.** Paginated pages return `count=len(data)` (page size, not total); the manager orders
  page loaded every product and order id into memory. **FIXED** (`project_status.md` §4 items 60
  and 62): all five endpoints return the total across pages, and the manager orders page filters,
  counts and pages in SQL (one subquery for the company's products), loading only the page's orders
  and their products.
- [ ] **24.** Draw is O(entries × preferences) plus O(ranks × campaigns × entries).
- [x] **25.** If `notify_managers_of_draw_completion` fails after commit, the Celery task's
  `except` notifies managers the draw *failed*. Anything after `commit_or_raise` in `draw_lottery`
  triggers it: the completion notification's own commit, or `delete_cached_concert_detail` when
  Redis is down (#11). Managers see "failed" for a draw that committed, Celery records the task as
  failed, and the failure notification's commit can itself fail and mask the original error. Fix:
  treat post-commit steps as best-effort (log, don't re-raise) so only errors before the commit
  reach the task's failure path.
  **Fix planned:** `docs/plans/lottery-draw-post-commit.md` (move post-commit steps into the task).
  **FIXED** (`project_status.md` §4 item 57): `draw_lottery` ends at its commit; `draw_lottery_task`
  runs the cache clear and the completion notification afterwards, each in its own guard, outside
  the `try` that leads to the failure notification. The failure notification is guarded too, so it
  can't mask the original error.
- [x] **27. Abandoned PayPal marketplace orders stay `pending` forever.** If the fan never approves
  on PayPal, `finalize_paypal_payment` never runs: the order, its payment and its shipping status
  stay `pending` with no deadline or sweep. No stock is held and the cart isn't cleared, so the fan
  can re-checkout, but the stale orders clutter order history and the manager orders page, feed the
  resale cap (#13), and look shippable (#26). Same root cause as #12 (no expiry for PayPal pending
  state); fix them together.
  **FIXED without a sweep** (`project_status.md` §4 item 55): the fan's next checkout cancels
  their own pending PayPal orders, and the cancel endpoint cancels one when they back out on
  PayPal. Orders left by a fan who never returns still stay `pending`; they block nothing. They
  still count toward the resale cap (#13), until that fan's next checkout cancels them.
- [x] **31. Stock gone between PayPal approval and capture leaves everything pending.** When the
  tier is sold out or a product is short at capture time, `finalize_paypal_payment` returns `None`
  without changing anything (`payment_service.py:142`, `:180`): the fan, who already approved on
  PayPal, gets a 404, and the ticket or order stays `pending`. Nothing was captured, so no money
  is lost, but it feeds #12 and #27. Mark the payment failed and cancel the ticket/order instead.
  Found in the 2026-11-13 review.
  **FIXED** (`project_status.md` §4 item 59): the payment fails, the ticket or order (and its
  shipping status) is cancelled, nothing is captured, and the endpoint answers 200 with
  `status: "failed"`, like a declined capture.
- [x] **32. Capture success is read from the order status only.** `finalize_paypal_payment` treats
  the capture response's top-level `status == "COMPLETED"` as paid (`payment_service.py:154`,
  `:183`) and never reads the capture's own status
  (`purchase_units[].payments.captures[].status`), which can be `PENDING` or `DECLINED` on a
  completed order. Not reproduced against the sandbox. Check the capture status too.
  Found in the 2026-11-13 review.
  **FIXED** (`project_status.md` §4 item 65): only a `COMPLETED` capture is paid; `DECLINED` (or
  any other) fails the payment; `PENDING`, or a completed order that lists no capture, leaves the
  payment and its ticket or order pending with the capture id kept. `capture_order` now asks for
  the full response (`Prefer: return=representation`). Settling a pending capture later is part
  of #8.
- [x] **33. A pending PayPal order can still be captured after its product is deactivated.**
  Applies once products are soft-deleted (#2). `finalize_paypal_payment` re-checks stock before
  capturing but not whether the product is still on sale, so an order placed while the product was
  active is captured and confirmed after a manager deactivates it. Left as is for now: the fan
  ordered while it was on sale, and stock is still enforced. To fix later, with the other PayPal
  pending-state items (#27, #31): treat an inactive product at capture like missing stock — fail
  the payment and cancel the order instead of capturing. Noted 2026-11-14.
  **FIXED** (`project_status.md` §4 item 59), together with #31 through the same code path.
- [x] **34. Fan order items have no product name.** `OrderItem` (`schema/marketplace/order.py`)
  carried ids, quantity and price only, so a deactivated product (gone from the store list, its
  detail a 404) showed as "Unknown product" in a fan's past orders. Found by the frontend's live
  e2e run, 2026-11-17. **FIXED** (`project_status.md` §4 item 61): `product_name` on every order
  item, read from the product row whatever its `is_active`.
- [x] **35. The forgot-password per-IP limit fires before the per-email one.**
  `POST /profile/forgot-password` has `rate_limit(3, 60, ip_key)` as a dependency, so from one
  network a 4th request within a minute gets the per-IP 429 (no `code`) and the per-email
  `too_many_reset_requests` is nearly unreachable. Both refuse, so it is safe; only the message
  differs. Options: raise the per-IP limit on this route (5–10/min), or check the email first.
  Found 2026-11-17. **FIXED** (`project_status.md` §4 item 63): the per-IP limit on this route is
  8/min, so one user's 4th request gets `too_many_reset_requests`.
- [x] **36. A PayPal failure at checkout was an unhandled 500.** `create_order` let
  `httpx.HTTPError` escape. **FIXED for order creation** (`project_status.md` §4 item 61): it is a
  502 `payment_gateway_unavailable`, with nothing created. The capture and webhook half is folded
  into #8, since what to answer there depends on reconciliation. Found 2026-11-17.
- [x] **37. A lottery win paid through PayPal past its deadline leaves the payment `pending`.**
  `finalize_paypal_payment` expires the ticket and releases its seat when the capture arrives
  after `payment_deadline_at`, but returns without touching the payment, which stays `pending`
  (`is_paid = false`) for an expired ticket forever. No money moves (nothing is captured), so
  it's a data-consistency bug: History and the payment status endpoint can show a pending payment
  for a ticket that is gone. Fix: end the payment as `cancelled` (or `failed`) in the same commit,
  like `_fail_uncapturable_payment`. Found 2026-12-08 while adding
  `test_a_paypal_capture_after_the_deadline_expires_the_ticket_without_capturing`.
  **FIXED** (`project_status.md` §4 item 69): the late capture ends the payment as `cancelled`,
  and the scheduled sweep cancels any pending payment left on an expired ticket.
- [x] **38. ~50 simultaneous authenticated requests stall the whole API for 10 s or more.**
  Found with `benchmark/` (2026-12-08): up to 40 fans buying one tier at once, every purchase
  answers in under 300 ms; at 100, 80 answer 500 after 10 or 20 s and the rest time out, and for
  those seconds every other request waits too. During the stall all pool connections are
  `idle in transaction` with the auth dependency's `SELECT users` as their last statement. A
  request authenticates in one FastAPI worker thread (`get_current_user` / `get_db`, sync), the
  session keeps that connection, and the sync route handler then needs a second worker thread.
  Once threads (40) + pool connections (5 + 5 overflow) requests are in flight, every thread waits
  for a connection held by a request that waits for a thread; nothing moves until `pool_timeout`
  (10 s) raises `QueuePool limit ... reached` -> 500. A pool of 50 only moved the threshold (40 of
  100 still failed). No data is wrong: nothing oversold, and the database stays consistent.
  Options: end the auth dependency's transaction before the handler runs (load the user, then
  `commit()` so the connection returns to the pool; needs care with `expire_on_commit`), or run
  auth and handler in one thread (async route + one `run_in_threadpool` block), plus admission
  control (`uvicorn --limit-concurrency` below threads + pool) so a spike gets a fast 503 instead
  of a 10 s stall. Reproduce: `benchmark/run_local.sh 100 1000 50 5`.
  **FIXED** (`project_status.md` §4 item 72): admission control caps in-flight requests below the
  worker-thread count; 100/200/400 simultaneous buyers now all succeed, 0 pool timeouts.
- [x] **39. A manager whose company is deleted sees every company's orders and products.**
  Deleting a company nulls its managers' `users.company_id` (the ORM does it, and the foreign key
  is `ON DELETE SET NULL` anyway) and leaves their role `manager`. `_scoped_company_id`
  (`app/router/marketplace/products.py`) and its copy in `app/router/marketplace/order.py` passed
  the manager's `None` on, and `None` there means "every company" (the admin meaning). Reproduced
  2026-12-08 with an integration probe: company B's order and album were hidden from company A's
  manager until company A was deleted, then both showed on `/order/manager-orders-page` and
  `/products/manager-products-page`, fan order data included.
  **FIXED** (`project_status.md` §4 item 73): `require_manager_or_admin` refuses a manager without
  a company with 403 `no_company`, so no service sees such a manager; and a company with managers
  can no longer be deleted (#40).
- [x] **40. Deleting a management company fails with 500, or orphans its managers.**
  `DELETE /management_companies/delete/{id}` is an ORM delete. Its relationships have no
  `passive_deletes`, so SQLAlchemy sets the children's `company_id` to `NULL` instead of letting the
  database cascade: for concerts, idols and groups that violates `NOT NULL` and the request fails
  with 500 (nothing is lost); for managers it succeeds and leaves them without a company (#39).
  Only a delete that bypassed the ORM would reach the database cascade through concerts to
  tickets and payments. Found 2026-12-08 tracing the foreign keys for the RBAC redesign; first
  written up as a cascade, corrected after reproducing it.
  **FIXED** (`project_status.md` §4 item 73): only an empty company (no concerts, idols, groups or
  managers) is deleted; otherwise 409 `company_not_empty`. The database backstop
  (`concerts.company_id ON DELETE RESTRICT`) and soft deactivation are phase 2 of
  `plans/rbac-redesign.md`.
- [x] **41. Any manager can change an ownerless product.**
  `ProductService._manager_scope_violation` returned "no violation" when a product's detail row
  has no idol or group, so a manager of any company could update, deactivate or delete it, and saw
  and shipped its orders, buyer names and emails included. A manager could also claim one through
  `POST /album_details/add` / `/merch_details/add`, which only checked the attached idol's company.
  Ownerless products come from admins (a manager's `add_with_detail` needs their own idol or
  group) and from `POST /products/bulk_products`, which every manager could call. Found
  2026-12-08.
  **FIXED** (`project_status.md` §4 item 73): ownerless products belong to the platform. Only an
  admin changes them, attaches them to an idol or group, sees their orders or ships them;
  manager pages leave them out; `bulk_products` is admin-only. `POST /products/add_product`, missed
  then, became admin-only in phase 1 (`project_status.md` §4 item 74).
- [x] **42. `users.is_active` is never checked.** No dependency or login path read it, so a
  deactivated account kept working. Found 2026-12-08.
  **FIXED** (`project_status.md` §4 item 73): an inactive user's token gets 401, and login and
  refresh refuse them (login answers like a wrong password). Deactivating someone is phase 3 of
  `plans/rbac-redesign.md`.
- [x] **43. Any manager can read any ticket.** `GET /tickets/{id}` (`app/router/events/ticket.py`)
  let every `admin` or `manager` through and only checked ownership for fans, so a manager of any
  company could read another company's tickets, the holder's `user_id` included. The frontend
  doesn't call it. Found 2026-12-08 while reviewing the RBAC plan.
  **FIXED** (`project_status.md` §4 item 73): the holder or an admin only, checked in
  `TicketService.get_ticket_for_user`.
- [x] **29. `manager-*-page` reads have no auth and no server-side company scoping.**
  `GET /concerts/manager-events-page`, `/groups/manager-groups-page`,
  `/idols/manager-idols-page`, `/idols/manager-idol-form-page`,
  `/products/manager-products-page` and `/products/manager-product-form-page` take no auth
  dependency; the product ones filter by a client-supplied `company_id`. The data is the same as
  the public listings, so nothing new leaks today, but they skip the RBAC every other manager
  route has and have no rate limit. `GET /order/manager-orders-page` is the exception and is
  scoped correctly.
  **FIXED** (`project_status.md` §4 item 48): all six require `require_manager_or_admin`, are
  rate-limited (`30/60s`, `user_key`), and a manager only gets their own company's rows.
- [x] **44. Order lines don't add up to what was charged.** Checkout taxes each cart line
  (`with_tax(unit * qty)`) for the total, but stored each order item's taxed *unit* price, and the
  manager's order page and product sales multiplied it back (`price * quantity`). For 2 x ¥15 the fan
  paid ¥33 and managers saw ¥34. Prices that are multiples of ¥10 never hit it, so the seed data hid
  it. Found 2026-12-23 while planning integer yen.
  **FIXED** (`project_status.md` §4 item 82): `orders_items.line_total` stores what was charged for
  the line, backfilled so each order's lines add up to its total, and every total shown is summed
  from it.
- [x] **45. The seed scripts crash on an empty database after 2026-12-15.** `seed.py` and
  `seed_ja.py` closed four lotteries on a fixed 15 December 2026. Once that passed, the entry window
  ended before it began, `chk_lottery_campaigns_window` refused the rows and nothing was seeded.
  Direct sales had a fixed end too (31 December), so events seeded after it couldn't be bought.
  Found 2026-12-23 setting up the live e2e suite.
  **FIXED**: both dates are relative to the day the script runs (lotteries close after 60 days,
  direct sales after 120). `tests/integration/test_seed_scripts.py` runs both scripts on an empty
  database, today and a year from now.
- [x] **46. Tickets sell for a concert that is over or cancelled.** Checkout and lottery entry check
  the campaign's status and window, never the concert, and cancelling a concert doesn't touch its
  campaigns. A 7 October show stayed on direct sale until 31 December, on the site too; for a
  cancelled one the page hides the button but the API still sells. The draw, paying for a win and the
  PayPal capture had the same gap. Found 2027-01-01 on the live site; reproduced by 21 failing tests.
  **FIXED** (`project_status.md` §4 item 84): `Concert.is_open_for_sales` is checked on all five
  paths, and a PayPal payment approved too late fails before the capture, so no money moves.
  Refunding tickets sold before a cancellation is not covered.
- [x] **47. A concert never ends by itself.** Only a manager could set `completed`, so concerts from
  October still said "On Sale" in January.
  **FIXED** (item 84): a scheduled job completes a concert 6 hours after it starts.

## 🔵 Code smells

- ~~Money as `float` (`total_price=float(...)`, `with_tax(float(...))`)~~ — fixed: every price and
  total is whole yen (`project_status.md` §4 item 82, `plans/integer-yen.md`).
- ~~Read-only `/payment/status/*` endpoints use `PATCH`~~ — fixed: they're `GET` (frontend
  `payment.service.js` must switch in the same release).
- ~~Empty lists return 404~~ — fixed: every list endpoint returns `[]` and page endpoints an
  empty page object (2026-09-29).
- ~~`/account/verify` returns 401 for "already verified"~~ — fixed: `409` for already verified,
  `400` for a bad token or unknown user (`ConflictError` added to `app/exception/common.py`).
- ~~No `logging` anywhere in `app/` — `print()` only; email failures swallowed~~ — fixed
  (`project_status.md` §4 item 53): every module logs through `logging`, and a failed email is
  logged with its traceback. Still not retried.
- ~~`verify_token_and_get_user_id` / `verify_rtoken_and_get_user_id` near-duplicates~~ — fixed:
  merged into `jwt_manager.decode_email_token(token, expected_type)`.
- ~~`CacheService` ↔ services import each other~~ — fixed: invalidation split into
  `app/cache/invalidation.py` (Redis only); `CacheService` inherits it (`architecture.md` §2).
- ~~Upload extension taken from client filename — `.html` with `Content-Type: image/png` gets
  served as HTML by `StaticFiles` on the API origin (stored XSS)~~ — fixed: the extension comes
  from the whitelisted content type (`storage.IMAGE_EXTENSIONS`). ~~S3 path reads the whole upload
  before size check~~ (fixed with #9).
- ~~PayPal `pg_payment_id` set from `generate_mock_id()` instead of the real capture id (needed for
  refunds)~~ — fixed: set from the capture response via `paypal_client.capture_id_from_response`.
- ~~`MAX_RANK` upper-case local; `create_order` currency default `"USD"` while all callers pass
  `"JPY"`; leftover tutorial comment in `main.py`~~ — fixed: renamed to `max_rank`, default is
  `"JPY"`, and the comment is gone.

## Suggested order (updated 2026-11-18)

Fixed so far: #1, #2, #3, #4, #5, #6 (mitigated), #7, #9, #10, #11, #12, #13, #14 (mitigated), #15,
#16, #17, #18, #19, #20, #21, #22, #23, #25, #26, #27, #28, #29, #31, #32, #33, #34, #35, #36
(checkout; the capture half is in #8), #37, #38, #39, #40, #41, #42, #43, #44, #45, #46,
#47, and ten code smells.

1. ~~Quick wins: #10, #15, #16, #17~~ (done).
2. ~~New quick wins: #26 require `confirmed` before shipping; #14 remove or disable the cancel
   route~~ (done).
3. **Security:** ~~#28 broken/unguarded address lookup~~ (done); ~~#7 spoofable IP rate limits~~
   (done); ~~#29 unauthenticated manager pages~~ (done).
4. ~~Data integrity and money: #2 product delete wipes order history (migration to `RESTRICT` +
   soft delete or block)~~ (done).
5. ~~**Planned:** #11 Redis outage handling and #25 committed draw reported as failed~~ (both
   done).
6. ~~**Auth:** #18, #19, then the plaintext-storage half of #20~~ (done).
7. **PayPal pending state:** ~~#12, #27~~ (done without a sweep: released on the fan's next
   checkout or on PayPal cancel), ~~#13~~ (the cap ignores cancelled orders), ~~#31, #33~~ (a
   capture whose goods are gone fails the payment). A scheduled sweep is still needed for unpaid
   lottery wins, which do hold seats (`project_status.md` §8).
8. **Needs design first:** #8 PayPal capture under locks / webhook reconciliation, with #30,
   the capture half of #36, and settling the captures #32 leaves pending (~~#32~~ itself is done).
9. **Whenever convenient:** ~~#22, #23~~ (done), #24.

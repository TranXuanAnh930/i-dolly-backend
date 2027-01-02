# Architecture

English | [日本語](architecture_JP.md)

How the codebase is organized and the conventions new code should follow. For the data model
(tables, RBAC, business logic), see `database-design.md`. For what's built vs. still open, see
`project_status.md`.

## 1. Tech stack

- **FastAPI** 0.122 (Python 3.12) + **Pydantic v2** (2.12.4) for request/response schemas.
- **PostgreSQL** via **SQLAlchemy 2.0** (`app/db/models/*`), **Alembic 1.17** for migrations — one
  linear chain, one concern per migration.
- **Redis** for caching (`app/cache/cache_service.py` + `invalidation.py`, msgpack-serialized, 5-minute TTL) and rate
  limiting (`app/cache/rate_limit.py`, fixed-window counters).
- **Celery** (`app/celery_app.py`), broker + result backend on the same Redis instance but a
  separate DB index (`CELERY_BROKER_DB=1` vs `REDIS_DB=0`) so task keys never collide with
  cache/rate-limiter keys. Runs the lottery draw job and every transactional email send
  (`app/tasks/lottery.py`, `app/tasks/email.py`) today; new tasks go in `app/tasks/` and must be
  added to `celery_app.py`'s `include=[...]` list — a task not listed there is never discovered by
  a worker, even if it's `@celery_app.task`-decorated.
- **JWT** (python-jose, HS256): short-lived access tokens + opaque UUID refresh tokens, stored in
  the `refresh_tokens` table only as their SHA-256 (`token_hash`; `app/utils/hashing.py`), rotated
  on every login/refresh, delivered as an
  `httponly/secure/samesite=none` cookie. `samesite=none` because the frontend and API are on
  different origins — a `Lax` cookie wouldn't survive the cross-site refresh call. A separate
  secret (`JWT_EMAIL_SECRET_KEY`) signs email-verification/password-reset tokens, discriminated by
  a `type` claim so one can't be replayed as the other. A reset token also carries `pwd`, a
  truncated SHA-256 of the password hash it was issued against; `set-password` rejects it once
  the hash differs, so a reset link works once. Changing the password (either way) revokes every
  refresh token; `change-password` then issues the caller a fresh pair.
- **bcrypt** via passlib for password hashing.
- A `mock` payment gateway (`PaymentGateway.mock`, driven by `simulate_succ`) plus PayPal;
  `PaymentGateway` stays an enum so a future gateway has somewhere to slot in. How PayPal is called:
  "Calling PayPal" below.
- **Resend** for transactional email, sent from the `app.tasks.email.send_email` Celery task —
  not `BackgroundTasks`, so a non-request-scoped caller (`lottery_draw_service.draw_lottery`, also
  a Celery task) can send mail too. Subject/body text for each email lives in
  `app/utils/email_templates.py`'s `EmailTemplate` enum, not inlined at the call site. With
  `settings.DEBUG=true`, email bodies (including verification/reset tokens) are logged at INFO
  instead of sent, since `.env.example`'s `RESEND_API_KEY` is a placeholder — must stay
  `false` in production.
- **anthropic** SDK for FAQ instant answers on the contact page
  (`app/services/shared/faq_answer_service.py`, model `claude-haiku-4-5`, structured output via
  `messages.parse`). Answers only from `app/content/faq.md` / `faq.ja.md`; off when
  `ANTHROPIC_API_KEY` is unset, and with `DEBUG=true` it logs the question instead of calling the API.
- **boto3** (only imported when `STORAGE_BACKEND=s3`) for S3-compatible image storage — see §3.
- Docker Compose (`app` + `postgres:16` + `redis`) for local dev; the Dockerfile runs
  `alembic upgrade head` before `uvicorn`. `PYTHONDONTWRITEBYTECODE=1` avoids a stale-bytecode
  issue on Docker Desktop Windows bind mounts.
- pytest + pytest-cov + fakeredis (`tests/conftest.py` swaps in a fake Redis client for the whole
  test session) + GitHub Actions → Codecov → Render deploy.

## 2. Layered architecture

Every feature follows the same three-layer split, inside one of four domain subpackages
(`identity/`, `talent/`, `events/`, `marketplace/`) plus a `shared/` subpackage for cross-domain
features (notifications, contact-form inquiries, FAQ instant answers).
`cart`/`order`/`payment`/`shipping` live under `marketplace/`; `events`'s ticket checkout depending
on `payment_service` crosses that boundary on purpose.

1. **`app/router/<domain>/<feature>.py`** — route functions only. Pulls `get_db`,
   `get_current_user`, `rate_limit(...)` as dependencies, calls one service method, translates the
   result into an HTTP response or `HTTPException`. No ORM queries, no business logic.
2. **`app/services/<domain>/<feature>_service.py`** — every function for a feature as
   `@staticmethod`s on one class (`class TicketService: @staticmethod def checkout_ticket(db,
   ...): ...`), called as `TicketService.checkout_ticket(db, ...)`. The class is a namespace,
   never instantiated — `db` is passed per call. Private helpers are `@staticmethod`s on the same
   class, called via `ClassName._helper(...)`. Module-level constants stay outside the class.
   Business logic and ORM queries live here, never in the router.
3. **`app/db/models/<domain>/<feature>.py`** — SQLAlchemy models, all inheriting `Base`.
   `app/schema/<domain>/<feature>.py` holds the paired Pydantic schemas (`*Create`,
   `*Read`/`*Out`/`*Response`, `*Update`) — response shapes are always separate classes from the
   ORM model, never the ORM model returned directly.

   Schemas inherit `ApiModel` (`app/schema/base.py`), not Pydantic's `BaseModel`: it marks a response
   field with a default as required in the OpenAPI schema, because it is always sent. `openapi.json`
   is that schema, committed for the frontend to generate its types from. `make openapi` rewrites it,
   and `tests/unit/test_openapi.py` fails when it is out of date, when a route has no
   `response_model`, or when a response field is optional.

   A generic ack response (`{"msg": "..."}`) uses `app/schema/common.py::MessageResponse` with
   `response_model=MessageResponse`. It lives outside every domain the same way
   `app/exception/common.py` does, since it's genuinely cross-domain. Page-shaped service
   functions (across `concert_service`, `idol_service`, `group_service`, `product_service`,
   `ticket_service`, `cart_service`, `order_service`, `cache_service`) construct and return the
   actual response schema instance rather than a bare `dict`. `product_service.
   _build_product_cards` returns `list[ProductCard]`, so callers read it by attribute
   (`card.artist`), not by dict key. `ProductWithCategoryRead` embeds the full `CategoryRead`
   object and is a separate schema from `ProductRead`, whose `category` field is a resolved name
   (`str`) built by `CacheService.get_cached_products`. `cache_service.py` follows the same
   one-class-of-`@staticmethod`s shape as item 2 above (`class CacheService: ...`, called as
   `CacheService.get_cached_products(db)`), not a flat module of functions. The cache is split in
   two to keep imports one-directional:
   - `app/cache/invalidation.py` (`CacheInvalidation`) holds every cache key and `delete_cached_*`
     method and depends only on Redis. Services that must invalidate inside their own transaction
     flow (checkout, payment finalize, the lottery draw) import this.
   - `app/cache/cache_service.py` (`CacheService(CacheInvalidation)`) holds the read-through
     `get_cached_*` methods, which call services to fill the cache. Only routers import it; they
     also call its inherited `delete_cached_*` right after a mutating service call.

   A service must never import `cache_service`, since that would recreate the cycle.

   **A Redis outage is not a site outage.** Every read goes through `app/cache/guards.py`:
   `cache_get` treats a Redis error as a miss (the page is built from Postgres) and `cache_set`
   skips the write. Every `delete_cached_*` carries `@best_effort`: a Redis error is logged and
   skipped, because it runs after a commit that can't be undone, and the response must report the
   committed write. The cost is a page up to 5 minutes stale (`TTL_SECONDS`) after Redis
   recovers; none at all when Redis restarts empty, as Render Key Value does. Transactional emails
   go through `app/utils/email_dispatch.py::dispatch_email`, which logs and drops an email the
   broker can't take. The lottery draw is the exception: queueing it is the whole operation, so
   `PUT /concerts/lottery-draw/{id}` answers 503. The Redis client (`app/cache/redis_client.py`)
   times out after `REDIS_SOCKET_TIMEOUT` (1 s) with one immediate retry, so a dead Redis costs
   about 2 s per call rather than a hung request. Only Redis errors are caught; any other
   exception still surfaces.

Cross-service calls go through the class too (`PaymentService.create_ticket_payment(...)`, never a
bare function). Two same-named functions in different service files (e.g. both
`direct_sale_campaign_service.add_campaign` and `lottery_campaign_service.add_campaign`) are
unrelated and fine to coexist. `unittest.mock.patch()` on a cross-service call needs the
fully-qualified `"app.services.<domain>.<file>.<ClassName>.<method>"` path.

`app/db/base.py` aggregates every model via direct import so Alembic's `Base.metadata` sees them
all — keep its import list in sync by hand when a model file moves.

### Error handling: exceptions, not sentinels

Services raise `NotFoundError` (404), `ForbiddenError` (403), or `BadRequestError` (400) —
subclasses of `ServiceError` in `app/exception/common.py` — at the point a check fails, with a
message naming that specific failure. The router wraps the call once:

```python
try:
    return XService.method(...)
except ServiceError as e:
    raise HTTPException(status_code=e.status_code, detail=str(e)) from e
```

- A private helper whose result a caller needs to *inspect and override* before deciding it's an
  error (e.g. `idol_service._validate_refs`) stays sentinel-returning rather than raising directly.
- Plain reads returning `False`/`None` on "not found," handled inline in the router
  (`if not result: raise HTTPException(404, ...)`), are unaffected by this convention.
  - A bare list-returning read (`db.query(X).all()`, no further transformation) never checks its
    own result for emptiness — `return db.query(X).all()` directly, typed `-> list[X]:`, not
    `list[X] | None`. `.all()` already returns `[]`, never `None`, and `[]` is exactly as falsy as
    `None` to the router's `if not result:`, so re-wrapping it adds a branch that can never do
    anything different from just returning the list. The same collapse applies to a single-object
    read that's *only* `db.get(...)`/`.first()` immediately returned — `return db.get(X, id)`
    directly, still typed `X | None` since that call itself can genuinely return `None`. It does
    **not** apply to a detail object built around one looked-up row (`IdolDetailRead(idol=...)`):
    a Pydantic model instance is always truthy, so its `if not entity: return None` guard is the
    only way the router can still tell "not found." Page and list objects built from collections
    (`EventsPageRead`, `CartDetailRead`, ...) have no such guard: empty is a valid result.
- **Checkout/payment exceptions** (`app/exception/checkout.py`): `CartItemError` and subclasses
  (`InsufficientStockError`, `PaymentAmountMismatch`, `UnsupportedGatewayError`, etc.), raised in
  the service, caught in the router, mapped to a status code. Use this shape for new multi-step
  flows.
- **DB-trigger errors** (`app/exception/db_triggers.py`): `TriggerViolationError` + 10 named
  subclasses, covering the 12 Postgres triggers (listed in `database-design.md` §7.5) plus the
  unique-constraint violations callers need to tell apart (duplicate idempotency key, duplicate
  ticket type). `commit_or_raise()` /
  `flush_or_raise()` replace a bare `db.commit()`/`db.flush()` at any write a trigger can fire on;
  each subclass carries its own `status_code`. A function can raise both a `TriggerViolationError`
  and a `ServiceError` (e.g. `ticket_service.checkout_ticket`) — the router catches both.

### Error codes in the response

Every error body is `{"detail": ..., "code": ...}` (the catalog is in `api-spec.md` §0). `detail`
is FastAPI's usual value; `code` is a stable snake_case identifier the frontend branches on instead
of parsing English text.

- All three families above (`ServiceError`, `CartItemError`, `TriggerViolationError`) inherit
  `CodedError` (`app/exception/common.py`), which gives each class a `code`. A raise site can
  override it for a more specific case: `BadRequestError("...", code="entries_closed")`. Give a
  new fan-facing business rule its own code; generic manager-form checks can keep the class code.
- `app/exception/handlers.py` (registered in `main.py`) builds the body. The code comes from, in
  order: an `ApiHTTPException` raised in a router (e.g. `code="invalid_credentials"`); the error
  the `HTTPException` was raised **from**; a default for the status (`not_found`,
  `not_authenticated`, `rate_limited`, ...). So routers keep the `raise HTTPException(...) from e`
  pattern above; **dropping `from e` silently downgrades the code** to the status default.
- Empty results aren't errors: list endpoints return `[]`, page endpoints an object with empty
  lists. `404` is only for a specific missing resource.
- A model validated by hand inside a router (e.g. from `Form(...)` fields) re-raises through
  `request_validation_error(e)`, so its 422 has the same field-error list as FastAPI's own.
- **Unexpected exceptions**: `UnhandledErrorMiddleware` (same module, added in `main.py` *before*
  `CORSMiddleware` so CORS wraps it) logs the traceback and returns a JSON 500 with
  `code: "internal_error"`. Without it, FastAPI builds the 500 outside every middleware, the
  response has no CORS headers, and the browser reports a network error instead of the 500.
- 422 request-validation errors keep FastAPI's list-of-field-errors `detail`, with
  `code: "validation_error"`.

### Route handlers: `def`, not `async def`

The whole stack under the routers is synchronous: SQLAlchemy `Session`, bcrypt, `httpx.post`
(PayPal) and boto3. FastAPI runs an `async def` handler directly on the event loop, so any blocking
call inside it stalls every other request in the process. It runs a plain `def` handler in its
threadpool instead. So **route handlers are `def`** unless they genuinely `await` something.

No handler is `async def`. The two places that used to force it were handled without
`run_in_threadpool` wrappers:
- **Uploads**: `storage.save()` is sync and reads `UploadFile.file`. Starlette has already spooled
  the whole upload before the handler runs, so that read is plain file I/O. Never call
  `UploadFile.read()` from sync code: it's async and returns an un-awaited coroutine.
- **Raw request body** (`paypal_webhook`): the one `await request.body()` lives in a small async
  dependency (`_raw_body`). FastAPI awaits async dependencies on the loop and still runs the `def`
  handler in the threadpool.

If a new route seems to need `async def`, first move the `await` into a dependency like this.

This also means requests in one process now really run concurrently. Previously every
handler ran start-to-finish on the loop thread, which accidentally serialized them per process.
The `FOR UPDATE` locking in checkout and the lottery draw is what keeps that safe.

### Calling PayPal: never inside a transaction

A PayPal call can take 10 seconds or more, and its answer can be lost after the money has moved. So:

- **No transaction is open during a call**, so it holds no row lock and no pooled connection. Commit
  or roll back first. After a commit, reading an attribute of a row opens a new transaction: copy
  what you need before it.
- **Reserve, then ask.** `PaypalCaptureService` (`app/services/marketplace/paypal_capture_service.py`)
  takes the seat or stock and sets `payment.capture_started_at` (claim), asks PayPal, then applies
  the answer once (settle). The capture endpoint, the webhook and a job in the worker all use it.
- **Only a definite answer ends a payment.** A timeout, a 5xx or an unknown order leaves it `pending`
  and reserved, for the webhook or the job to look up.
- **Every call that changes something has a request id**, so repeating it can't charge twice.
- Code that ends a payment another way (cancelling, the unpaid-win sweep) checks
  `payment.capture_in_progress` with the payment locked, and leaves a claimed one alone.

## 3. Cross-cutting pieces

- **Logging** (`app/config/log_config.py`): every module logs through
  `logging.getLogger(__name__)`, so the app's loggers all sit under `app`. `configure_logging()`
  sets that branch to `LOG_LEVEL` (default `INFO`) and, when the root logger has no handler yet,
  adds one writing `time level logger: message` to stdout. It runs in `main.py` and in
  `app/celery_app.py`. Under uvicorn that stdout handler prints the records; in the Celery worker,
  Celery replaces the root handlers at startup and the records come out in Celery's format at its
  `--loglevel`. Library loggers (SQLAlchemy, httpx, ...) stay at the root's default `WARNING`. No
  `print()` in `app/`. Failed emails are logged with their traceback and not retried.
- **`app/deps/auth.py::get_current_user`** — decodes the bearer JWT, loads the `Users` row
  (refusing a deactivated one), sets `request.state.user` (read by the rate limiter's `user_key`).
- **Authorization: `app/authz`** (`plans/rbac-redesign.md` §3.5). `Permission` is an enum tagged
  company / shared / platform; `roles.py` maps company roles to permissions (admins hold all);
  `Principal.from_user(user)` says who is acting and what they hold: a manager's permissions come
  from their stored `company_role`, and a deactivated company or account leaves them none
  (`get_current_user` loads the company in the same query). Shared schema + a `company_id`
  column + service-layer checks, not per-tenant Postgres schemas or row-level security.
  - **A new staff route** declares one permission: `current_user: Users =
    Depends(require(Permission.X))` (`app/authz/deps.py`). The gate only asks "holds X for some
    company". Then add the route to `tests/unit/test_route_permissions.py`'s table and name the
    permission in its `api-spec.md` heading (EN and JP: ``🔒 `talent.manage` ``); that test fails on
    a route that needs a user and has no gate (unless it's one of the user's own routes), and on a
    heading that doesn't name its gate's permission.
  - **What the frontend sees:** `GET /profile/me` lists the account's `permissions` (and its
    `company`), and a 403 for a missing permission carries `permission` in the body: the gate sets
    it on its `ApiHTTPException`, `authorize` on its `ForbiddenError`, and the error handler copies
    it from either. The frontend shows and hides staff UI from those, not from role strings.
  - **The service checks the company**: `authorize(current_user, Permission.X, company_id,
    message)` raises `ForbiddenError`; admins pass, anyone else needs the permission and their own
    company, and a resource with no company (`None`: an ownerless product) is the platform's.
    `company_id` may be a function, called only for non-admins, when the lookup should be skipped
    for an admin. The lookup tables every company shares use `authorize_shared`.
  - **Lists** take `scope_for(current_user, Permission.X, requested_company_id)`, a `CompanyScope`
    (every company, one company, or none) — never `company_id=None` meaning "all". Admins choose a
    company or get all, with ownerless products; staff get their own company whatever they ask.
  - **Which company owns a row** is in `app/authz/ownership.py` (`company_of_artist`,
    `company_of_product`, `company_of_ticket_type`); a product reaches its company through its
    album/merch detail's idol or group.
  - Rules about the account type stay in the services: only fans buy, managers can't change a
    price after creation.
  - **A change to a company's staff** (role, deactivation, removal, promotion, deletion) goes
    through `app/services/identity/membership.py`: call `ensure_owner_remains(db, user,
    stays_owner=…, stays_member=…)` before changing the user (it takes the company row lock and
    raises 409 `last_owner`), and `revoke_sessions(db, user.id)` with the change. Lock an invitation
    row before the company row, the order `accept` uses.
  - **An authorization-relevant change** (access, accounts, companies, prices, the draw, overrides)
    calls `audit.record(db, actor, AuditAction.X, AuditTarget.Y, target_id, company_id=…,
    changes=audit.diff(before, after))` (`app/services/shared/audit.py`) before the commit, after
    every check that can refuse it, and only when something changes. It never commits on its own.
    A new action goes in `AuditAction` and the table in `api-spec.md` §2 `Audit log`.
- **`app/cache/rate_limit.py::rate_limit(limit, window, key_func)`** — a dependency factory
  (`Depends(rate_limit(5, 60, ip_key))`). Keys fold in the route path (`_route_key`) so endpoints
  sharing a `key_func` don't share a counter. Each request runs one `MULTI` transaction:
  `SET key 0 EX window NX` (create the window's counter with its TTL, only if it doesn't exist)
  then `INCR`. Both run as one unit, so there's no check-then-act race between concurrent requests
  and no way for a crash to leave a counter without an expiry (which would rate-limit that client
  forever). A transaction is enough because neither command depends on the other's result; logic
  that has to branch on a value read mid-way would need a Lua script instead. Past the limit it
  reads the `TTL` (a separate call, only for the 429 message). On a Redis error it logs a
  one-line warning (no traceback, so an outage doesn't flood the logs) and lets the request
  through (fail-open). A third key function, `user_or_ip_key`, is
  for auth-optional routes (`get_current_user_optional`): it keys on the user when a token was
  sent and falls back to the `ip_key` bucket for guests. `user_key`/`user_or_ip_key` read
  `request.state.user`, which the auth dependencies set, so `rate_limit()` makes its limiter
  depend on `get_current_user` (for `user_key`) or `get_current_user_optional` (for
  `user_or_ip_key`) itself. FastAPI resolves a dependency once per request, so a route that also
  declares it doesn't authenticate twice, and the order of the dependencies in a route's
  signature doesn't matter. A `user_key` limiter on a route with no auth dependency makes the
  route require login (401). `ip_key` takes the visitor's address from `client_ip()`, the one function that decides it.
  Each trusted proxy appends the address it received the request from to `X-Forwarded-For`, so
  with `TRUSTED_PROXY_HOPS` proxies in front the visitor is that many entries from the right;
  everything further left was written by the client and is ignored. With the setting at `0`
  (local dev), a header shorter than expected, or an entry that isn't an IP, it falls back to the
  peer address. Nothing rewrites `request.client`: `main.py` no longer installs
  `ProxyHeadersMiddleware`, whose `trusted_hosts="*"` took the leftmost, client-written entry
  (`docs/bugs.md` #7).

  **Per-account limits.** IP limits can't stop an attacker with many real IPs, so two routes also
  count per email: `POST /account/login` allows 5 failed attempts per 15 minutes (checked before
  the password; a success clears the count) and `POST /profile/forgot-password` allows 3 requests
  per hour (its per-IP limit, 8/min, is set above that so a single user sees the per-email 429). Both count registered and unregistered addresses the same way, so the 429 doesn't
  reveal whether an account exists, and key on a SHA-256 of the lower-cased email. The trade-off:
  anyone who knows an address can lock its login for up to 15 minutes.

  **Coverage policy**:

  | Tier | Key | Typical limit | Why | Examples |
  |---|---|---|---|---|
  | Auth / brute-force | `ip_key` | 3–10 / 60s | Credential stuffing resistance | `register`, `login`, `forgot_password` |
  | Money / inventory | `user_key` | 3 / 60s | Reserves scarce inventory or money | `checkout_order`, `checkout_new_ticket`, `apply_to_lottery`, `add_to_cart` |
  | Privilege escalation | `user_key` | 3 / 60s | Grants elevated access | `make_admin`, `create_manager` |
  | Authenticated reads | `user_key` | 10–60 / 60s | Cheap, still worth a ceiling; polled/bootstrap reads get the top of the range | `notifications/unread-count` (60), `me` (60), `payment/status*` (20) |
  | Public reads | `ip_key` / `user_or_ip_key` | 10–30 / 60s | Anti-scraping / DB cost control | `products/all`, `products/store-page`, `*/detail` (30), `products/search` (10) |
  | Contact form | `user_or_ip_key` | 3–5 / 600s | A submit can email an arbitrary address; an instant answer costs a paid API call | `inquiries/submit` (3), `inquiries/instant-answer` (5) |
  | Manager/admin CRUD | `user_key` | 20–30 / 60s | Safety net against a retry-loop, not a security control | most `talent`/`events`/`marketplace` admin routers |

- **Image storage (`app/utils/storage.py`)** — an ABC (`StorageBackend`) with
  `LocalStorageBackend`/`S3StorageBackend`, selected by `settings.STORAGE_BACKEND` via
  `get_storage()`. Every upload call site goes through `get_storage()`, never a backend directly.
- Domain exceptions (§2) are caught centrally in the router that raises them.
- **Admission control (`app/middleware/concurrency_limit.py`)** — caps in-flight requests at
  `MAX_CONCURRENT_REQUESTS`, below FastAPI's worker-thread count: the sync dependencies keep a
  pooled connection across thread hops, and more requests than threads in flight can deadlock the
  threads against the pool (`docs/bugs.md` #38). The rest queue, then get 503 `server_busy`.
- **Analytics pipeline (`app/services/analytics/`)** — services record business events into the
  `domain_events` outbox in the same transaction as the change (`DomainEvents.*`); the worker's
  `app.tasks.analytics.run_etl` applies them exactly once to the `analytics.fact_*` tables
  (`AnalyticsEtl`); `GET /analytics/concerts/{id}` reads only the facts. New code that should be
  counted adds an event where the change commits, never a job that scans OLTP tables.
  (`docs/project_status.md` §4 item 71.)

## 4. Running locally

```bash
cp .env.example .env   # fill in real secrets
docker compose up --build
# API docs: http://localhost:8000/docs
```

`docker compose up` also starts a `worker` service (`/start-worker.sh`: `celery -A app.celery_app
worker --beat`, so it also runs the periodic jobs in `celery_app`'s `beat_schedule`). New
tables/columns always go through an Alembic migration, never `Base.metadata.create_all()`. Enum
types use an atomic idempotent `DO $$ BEGIN CREATE TYPE ... EXCEPTION WHEN duplicate_object THEN
NULL; END $$;` block rather than `Enum.create(bind, checkfirst=True)`, which isn't
crash-loop-safe. A `GENERATED ALWAYS AS ... STORED` column can't cast to a Postgres enum (the cast
function is `STABLE`, not `IMMUTABLE`) — use `VARCHAR` instead (see `venues.size`).

Tests: `pytest --cov=app`, split into `tests/unit/` (mocked, no DB) and `tests/integration/` (real
`TestClient`, needs Postgres). `tests/conftest.py` redirects `DATABASE_URL` onto a dedicated
`<name>_test` database before integration tests run, so they never touch dev data. CI spins up
Postgres 16 + Redis, runs migrations, runs pytest with coverage, uploads to Codecov, then deploys
to Render on `main`.

## 5. Conventions for new code

- Log with `logger = logging.getLogger(__name__)`, never `print()`. Use `logger.exception(...)`
  inside an `except` block when the traceback matters, and a one-line `logger.warning` for an
  expected, repeated failure (for example, Redis down on every request).
- Route prefixes are lowercase, matching every existing router (`/cart`, `/categories`,
  `/order`, `/payment`, ...).
- Every mutating/user-scoped query filters by `user_id` or `company_id` at the query level, not
  just via `get_current_user`.
- Pydantic schemas wrapping an ORM object set `model_config = {"from_attributes": True}`.
- `with_for_update()` locks a row before a mutating decision; keep the lock and the write in the
  same transaction — don't let another `db.commit()` land in between.
- **Every model file imports `Base` from `app.db.base_class`, never `app.db.base`.**
  `app/db/base.py` is a pure aggregator that re-exports `Base` from `base_class`; importing it
  back from `app.db.base` in a model reopens a circular-import bug (`app/deps/auth.py` and
  `app/router/marketplace/products.py` both import `app.db.models.identity.user` directly).
- New model modules must be added to `app/db/base.py`'s import list, or standalone scripts can hit
  `InvalidRequestError: ... failed to locate a name` when SQLAlchemy resolves a string-based
  `relationship()` reference.
- Once the ETL pipeline is built (`project_status.md` §5), writes feeding it should emit a
  `domain_events` outbox row in the same transaction. That table doesn't exist yet — don't create
  one ad hoc for a single feature.
- Verification: CI runs `alembic upgrade head` and the full test suite (unit + integration)
  against Postgres 16 + Redis on every push/PR. When a change is made without a reachable
  Postgres, fall back to `py_compile` sweeps and AST-based static checks (every
  `ForeignKey`/`relationship(back_populates=...)` pair resolves and is reciprocal; every intra-app
  import resolves) and say so — that's a substitute, not a replacement, for CI.
- **Every function needs a return type, every parameter needs a type** — enforced by ruff's `ANN`
  rules. `tests/*` and `scripts/*` are exempt.
  - The old sentinel-return convention (`Literal["forbidden", "not_found"]`) is superseded by the
    exception hierarchy in §2 wherever a router used `_raise_for`/`_raise_for_link` — those
    functions now return just the success type. A plain read's empty-result sentinel is `None`
    (`Object | None`), not `Literal[False]` — `None` is Python's actual "nothing here" value, and
    it's what `db.get(...)`/`.first()` already return on a miss, so a read that wraps one of those
    doesn't need to invent a second falsy value meaning the same thing. A private multi-value
    sentinel helper like `idol_service._validate_refs` still returns a sentinel rather than raising
    (see the bullet below this one) — but the sentinel itself is a local `class _RefIssue(str,
    Enum)` next to the helper, not a bare `Literal["a", "b", ...]`, for the same reason the next
    bullet gives for model columns: a typo in a member name is a `NameError`/`AttributeError` at
    the call site instead of a string that silently never matches any `if error == "...":` branch.
    `Literal` is still right for a genuinely one-off inline type hint, just not for a value set
    that gets compared against in more than one place.
  - **A fixed set of string values (role, status, sale method, tier, notification type, ...) is a
    `class X(str, Enum)` in the schema file that already owns the field's Read/Update model, never
    a bare `str` with the allowed values just noted in a comment.** The model's `Column` wires the
    same class in — `Column(Enum(OrderStatus, name="order_status_enum"))` — instead of a
    module-level `Enum("a", "b", "c", name=...)` with no Python-side type at all; `server_default=`
    stays the plain string label, since that's DDL text, not a Python default. This makes an
    invalid value a Pydantic validation error at the API boundary instead of a `CHECK`/enum
    violation surfacing as a raw `IntegrityError` deep in a commit. `role`/`TicketType.tier`/
    `TicketType.sale_method`/`Concert.status`/`LotteryCampaign.status`/`DirectSaleCampaign.status`/
    `LotteryEntry.status`/`Ticket.status`/`Notification.type`/`Notification.status`/
    `AlbumDetail.format` all follow this now. Doesn't apply to the exception-hierarchy sentinel
    strings from two bullets up (`Literal["forbidden", "not_found"]` and friends, now raised
    exceptions, not returned values) — those were never a model column's value set. A private
    multi-way sentinel *helper* like `_validate_refs` is a middle case: not a model column either,
    but compared against in more than one place, so it gets the enum treatment too (`_RefIssue`)
    rather than `Literal`, per the bullet just above.
  - **FastAPI gotcha**: a route's own return-type annotation becomes an implicit response schema
    when the decorator has no `response_model=`. A bare SQLAlchemy ORM class there crashes the app
    at import time. Always declare a `response_model=` (tested, see §2), also on a route that returns
    a `JSONResponse` to set a cookie: FastAPI doesn't check that body, so build it from the model.

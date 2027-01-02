# Deployment — Render (API) + Supabase (Postgres) + Render Key Value (Redis)

English | [日本語](deployment_JP.md)

How to take this repo from local Docker Compose to a live deployment: API on Render, database on
Supabase, cache/rate-limiter on Render's own Redis-compatible add-on, and image uploads on
S3-compatible object storage. The full migration chain runs from empty in CI (Postgres 16) on
every push and has already been applied to the live Supabase database (`project_status.md` §1/§3),
so a fresh deploy's `alembic upgrade head` is a known quantity — but still watch it on the first
boot against a new database; see §8's rollback note.

## 0. Accounts you'll need

- [Render](https://render.com) — hosts the API and (per the storage/Redis choices below) the
  cache.
- [Supabase](https://supabase.com) — hosts Postgres.
- An S3-compatible object storage account for idol/product image uploads — AWS S3, Cloudflare R2,
  or DigitalOcean Spaces all work unchanged (`app/utils/storage.py` already supports all three via
  env vars, no code change). Cloudflare R2 has the most generous free tier if you don't already
  have a preference.
- A real Resend account is **not** required to deploy — `app/config/settings.py` requires
  `RESEND_API_KEY`/`FROM_EMAIL` to be *set* (Pydantic will refuse to boot otherwise) but nothing
  forces them to be valid unless you actually exercise the email-sending code paths. A placeholder
  value is fine for a portfolio deploy; see the table in §7. The mock payment gateway needs no
  configuration; the PayPal path needs a PayPal Sandbox app's credentials (the `PAYPAL_*` rows in
  §7) — without them only the mock gateway works.

## 1. Code changes this deploy needed (already done)

Two things in this repo were hardcoded to local-dev assumptions and would have silently broken a
real deploy — both are already fixed as of this doc:

- **CORS** (`main.py`) — was a hardcoded `["http://localhost:8080"]`. Now reads a `CORS_ORIGINS`
  env var (comma-separated origins), defaulting to the same value so local dev is unaffected. Set
  this to your real frontend's origin(s) in Render (§7).
- **Email verification link** (`app/services/identity/auth_service.py`) — was hardcoded to a specific old
  Render domain from before this project was renamed. Now reads `BASE_URL` (§7).

Nothing else needs code changes to deploy — `Dockerfile` already runs `alembic upgrade head` then
`uvicorn main:app --host 0.0.0.0 --port $PORT` on boot, and `$PORT` is exactly the env var Render
injects into every web service automatically.

## 2. Supabase — Postgres

1. Create a new Supabase project (pick a region close to where you'll deploy the Render service —
   cross-region DB round-trips add real latency to every request).
2. **Settings → Database → Connection string.** Supabase gives you several variants — use the
   **Session pooler** connection string (port `6543` or `5432` depending on Supabase's current
   naming), not the raw direct connection. Two reasons:
   - Supabase's direct connection is IPv6-only on new projects unless you pay for the IPv4
     add-on; Render's outbound network may not route IPv6, and the failure mode (connection
     just hangs/times out) is confusing to debug blind. The pooler is IPv4-reachable.
   - This app is a long-lived server process with its own SQLAlchemy connection pool
     (`app/db/session.py`'s `create_engine(..., pool_pre_ping=True)`, default pool size), not a
     serverless function — so prefer **Session mode** over **Transaction mode** pooling if
     Supabase asks you to choose: transaction-mode pgbouncer doesn't support session-level
     features SQLAlchemy may rely on (e.g. prepared statements), session-mode does.
3. Copy that connection string — it's your `DATABASE_URL` (§7). It already includes
   `sslmode=require`; don't strip it.
4. You do **not** need to run any SQL by hand — the Dockerfile's `alembic upgrade head` on first
   boot creates every table, trigger, and enum type from the migrations in `alembic/versions/`
   (64 at the time of writing, one linear chain).

## 3. Object storage (S3-compatible) — for durable image uploads

Local disk storage (`STORAGE_BACKEND=local`) doesn't survive a Render redeploy — the filesystem is
ephemeral. Since durability was the chosen option here:

1. Create a bucket in your chosen provider (S3 / R2 / Spaces).
2. Make it public-read for the `idols/` and `products/` prefixes (or front it with a CDN and set
   `S3_PUBLIC_URL_BASE` — see below) — uploaded images need to be fetchable by a browser without
   auth, same as the local-disk path today.
3. Create an access key scoped to just that bucket (not a full-account key).
4. Set these env vars in Render (§7): `STORAGE_BACKEND=s3`, `S3_BUCKET_NAME`, `S3_REGION`,
   `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and — only for R2/Spaces (skip for real AWS S3) —
   `S3_ENDPOINT_URL` pointing at your provider's S3-compatible endpoint. No code changes needed;
   `app/utils/storage.py` already branches on `STORAGE_BACKEND`.

## 4. Redis — Render's Key Value add-on

1. In the Render dashboard, create a new **Key Value** (Render's current name for its
   Redis-compatible offering) instance in the **same region** as the web service you're about to
   create in §6 — same-region matters here, not just for latency: it's what makes the free
   *internal* connection available.
2. Use its **Internal Connection** details (a private hostname + port reachable only from other
   Render services in the same region), not the external one. Render's internal network doesn't
   require TLS or a password for this, which matters because **`app/cache/redis_client.py` only
   connects with `host`/`port`/`db` today — it has no password or TLS support.** If you ever move
   Redis off-Render (Upstash, etc.) or need the external connection string, that's a small code
   addition (`password=`, `ssl=True` on the `redis.Redis(...)` call) not present yet.
3. Set `REDIS_HOST` to the internal hostname, `REDIS_PORT` to its port (usually `6379`), `REDIS_DB`
   to `0`.

## 5. Render — the Celery worker

The worker runs two task modules — the manager-triggered lottery draw
(`app.tasks.lottery.draw_lottery`, `docs/project_status.md` §8) and every transactional email send
(`app.tasks.email.send_email`) — so it's a required part of the deploy. It also runs the
periodic jobs: the expiry sweep for unpaid lottery wins (`app.tasks.maintenance`, every
`LOTTERY_SWEEP_INTERVAL_SECONDS`, default 300), the analytics ETL (`app.tasks.analytics`, every
`ANALYTICS_ETL_INTERVAL_SECONDS`, default 60), the audit log's 90-day prune
(`app.tasks.maintenance.prune_audit_events`, every `AUDIT_PRUNE_INTERVAL_SECONDS`, default 86400;
`AUDIT_RETENTION_DAYS`, default 90), completing concerts that are over (every
`CONCERT_COMPLETION_INTERVAL_SECONDS`, default 600), finding out what happened to PayPal payments that
have no answer yet (every `PAYPAL_RECONCILE_INTERVAL_SECONDS`, default 300) and, when `DEMO_AUTO_SCHEDULE` is on, adding the
demo's next shows (every `DEMO_SCHEDULE_INTERVAL_SECONDS`, default 3600), through Celery Beat **embedded in the worker**
(`--beat` in `/start-worker.sh`), so there is still no second scheduler process to deploy. Keep
this worker at one instance: each extra instance would run its own scheduler (the sweep is safe to
run twice, but there's no reason to).

1. **New → Background Worker** (not Web Service), same repo, same `Dockerfile`.
2. **Start Command**: `/start-worker.sh` (overrides the image's default `CMD`, which is the web
   service's `/start.sh`).
3. Same region as the Key Value instance from §4, for the internal Redis connection.
4. Env vars: the worker loads the same `Settings` class as the web service, so it needs **every
   required variable** from §7 (database, Redis, all three `JWT_*` secrets, the three
   `*_EXPIRE_*` values, `RESEND_API_KEY`/`FROM_EMAIL`) or it won't boot — not just the ones it
   uses. It sends every transactional email, so `RESEND_API_KEY`/`FROM_EMAIL`/`DEBUG` must match
   the web service's. `CELERY_BROKER_DB` defaults to `1` and doesn't need to be set unless you want
   a different index. No migration step here; the web service's boot already runs `alembic upgrade head`
   against the same database.

## 6. Render — the web service

1. **New → Web Service**, connect the `TranXuanAnh930/i-dolly-backend` GitHub repo.
2. **Runtime: Docker.** Render will build from the repo's `Dockerfile` directly — no build/start
   command needed, the Dockerfile's own `CMD ["/start.sh"]` handles both `alembic upgrade head`
   and starting `uvicorn`.
3. Region: same as the Key Value instance from §4 (for the internal Redis connection to work) and
   as close as practical to your Supabase region.
4. Instance type: **Starter** (about $7/month), which the live API uses. The free tier also runs the
   app, but it sleeps after 15 minutes without traffic (§11).
5. Add every env var from the table in §7, then create the service. The first deploy will build
   the image, run migrations, and start the app — watch the deploy logs for the migration step
   specifically (§8).

## 7. Environment variables — full checklist

| Variable | Value | Notes |
|---|---|---|
| `DATABASE_URL` | Supabase session-pooler connection string (§2) | |
| `DATABASE_NAME` / `DATABASE_USER` / `DATABASE_PWD` | any non-empty values, e.g. copied from the Supabase connection string | Required by `app/config/settings.py`'s schema but **not actually read anywhere in `app/`** — vestigial from the original docker-compose-only setup. Set them so the app boots; not worth a code change just for this. |
| `JWT_SECRET_KEY` / `JWT_REFRESH_SECRET_KEY` / `JWT_EMAIL_SECRET_KEY` | three distinct random secrets | Generate with `python -c "import secrets; print(secrets.token_hex(32))"`, once each |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | matches `.env.example` |
| `REFRESH_TOKEN_EXPIRE_DAYS` | `7` | |
| `EMAIL_TOKEN_EXPIRE_MINUTES` | `60` | |
| `REDIS_HOST` / `REDIS_PORT` / `REDIS_DB` | from §4 | internal hostname, usually `6379`, `0` |
| `REDIS_SOCKET_TIMEOUT` | omit (`1.0`) | seconds before a cache or rate-limiter Redis call gives up |
| `CELERY_BROKER_DB` | `1` (default, can be omitted) | only relevant if the Celery worker (§5) is deployed too |
| `RESEND_API_KEY` / `FROM_EMAIL` | real key, or a placeholder | sends every transactional email, including contact-form confirmations |
| `ANTHROPIC_API_KEY` | Claude API key, or **omit** | turns on AI answers on the contact page (`POST /inquiries/instant-answer`). Omitted = the endpoint always answers "not answerable" and the frontend just shows the form. |
| `DEBUG` | **omit, or `false`** | dev-only: logs verification/reset tokens when a placeholder `RESEND_API_KEY` can't actually deliver (`architecture.md`'s Resend note). Leaving it unset defaults to `false`, which is what you want here — these token bodies have no business in Render's shared logs. |
| `BASE_URL` | `https://<your-render-service>.onrender.com` | used to build the email verification link |
| `FRONTEND_BASE_URL` | your frontend's real origin | builds PayPal's `return_url`/`cancel_url`; defaults to `http://localhost:8080` |
| `PAYPAL_CLIENT_ID` / `PAYPAL_CLIENT_SECRET` | from a PayPal Sandbox (or live) app | omit to run with the mock gateway only. Set them on the **worker** too, with the same values: it asks PayPal about payments that have no answer yet |
| `PAYPAL_MODE` | `sandbox` (or `live`) | on the worker too |
| `PAYPAL_WEBHOOK_ID` | the webhook's id from the PayPal dashboard | used to verify `POST /payment/paypal/webhook` signatures |
| `CORS_ORIGINS` | your frontend's real origin(s), comma-separated | e.g. `https://your-frontend.vercel.app` |
| `LOG_LEVEL` | omit (`INFO`) | the app's own log level; `DEBUG`, `INFO`, `WARNING` or `ERROR`. Set it on the worker too if you change it |
| `MAX_CONCURRENT_REQUESTS` | omit (`32`) | requests worked on at once; keep it below FastAPI's 40 worker threads or a burst can stall the API (`docs/bugs.md` #38). `REQUEST_QUEUE_TIMEOUT_SECONDS` (`10`) is how long the rest wait before a 503 `server_busy` |
| `DEMO_AUTO_SCHEDULE` | `true` on a demo's **worker**, otherwise omit (`false`) | when a seeded concert is over, adds its next show, already on sale. Only touches the three seeded companies. Never turn it on for a real event list |
| `TRUSTED_PROXY_HOPS` | the measured number of proxy hops (see below) | default `0` ignores `X-Forwarded-For`, which behind Render puts every visitor in one rate-limit bucket |
| `STORAGE_BACKEND` | `s3` | per the chosen option in §3 |
| `S3_BUCKET_NAME` / `S3_REGION` / `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | from §3 | |
| `S3_ENDPOINT_URL` | your provider's endpoint | **omit for real AWS S3**, required for R2/Spaces |
| `S3_PUBLIC_URL_BASE` | optional CDN/custom domain | falls back to a computed bucket URL if unset |

**Measuring `TRUSTED_PROXY_HOPS`.** Each proxy in front of the app appends the address it got the
request from to `X-Forwarded-For`; the setting is how many of those trusted entries there are.
Too high trusts an entry the client wrote (spoofable limits, `docs/bugs.md` #7); too low
rate-limits visitors together. Measure it, don't assume:

1. Temporarily log `request.headers.getlist("x-forwarded-for")` and `request.client.host` in the
   `/` handler and deploy.
2. `curl -H "X-Forwarded-For: 1.2.3.4" https://<your-api-domain>/` — through the public domain,
   so any CDN or DNS proxy in front of Render is counted too.
3. In the logged header, the number of entries after `1.2.3.4` is the value to set. The first of
   them should be your own public IP.
4. Remove the log line, set `TRUSTED_PROXY_HOPS`, redeploy. Measure again if the proxy setup
   changes (for example switching a DNS record between proxied and DNS-only).

## 8. First deploy — migrations are the real risk here

Watch the Render deploy log for the `Running Alembic migrations...` line the Dockerfile prints.
The chain (including the UUID primary-key rewrite and all 12 triggers) runs clean from empty in CI
and has been applied to Supabase, but a new database or a new migration can still fail here. If
it fails partway through:

- Render's log will show which revision failed and the raw Postgres error.
- Fix forward: correct the migration file, commit, and let Render redeploy — don't hand-edit
  Supabase's schema directly, or the migration history and the live schema will drift apart.
- If a migration partially applied before failing (e.g. a `CREATE TABLE` succeeded but a
  subsequent `CREATE TRIGGER` in the same file didn't), you may need to manually drop what that
  one migration created in the Supabase SQL editor before retrying — Alembic doesn't
  auto-rollback a failed migration's own DDL within Postgres's transactional DDL, but multiple
  `op.execute()` calls in one `upgrade()` aren't automatically one atomic unit either. Cross this
  bridge only if it actually happens; don't pre-solve it speculatively.

## 9. Wire up CI/CD auto-deploy (optional, already scaffolded)

`.github/workflows/test.yml` already has a `deploy` job that `curl`s a `RENDER_DEPLOY_HOOK` secret
on every push to `main` after tests pass — this was set up for the original fork's Render service,
so the secret needs to be re-added for this repo:

1. In the new Render service's **Settings → Deploy Hook**, copy the deploy hook URL.
2. In `TranXuanAnh930/i-dolly-backend`'s GitHub repo **Settings → Secrets and variables → Actions**,
   add `RENDER_DEPLOY_HOOK` with that URL. The workflow's other secrets (`JWT_SECRET_KEY`, etc.)
   are only used by the *test* job against the CI Postgres/Redis services, not the real deploy —
   they don't need to match your Render env vars.

## 10. Post-deploy smoke test

1. `https://<your-service>.onrender.com/docs` — Swagger UI should load.
2. `POST /account/register` → `POST /account/login` — confirms the DB connection and JWT flow.
3. `GET /products/all` — confirms Redis (product-list cache) is reachable.
4. If you seed data: `render shell` into the service (or a one-off Render job) and run
   `python scripts/seed.py` (or `python scripts/seed_ja.py` for the Japanese version) — it's
   idempotent, safe to run once against the fresh Supabase DB.
5. Rate-limit check: send about 12 wrong-password `POST /account/login` requests, each with a
   different fake `X-Forwarded-For` value and a different email — the 11th should be a 429. Then
   confirm a request from a second network isn't already limited.

## 11. Known limitations carried into this deploy

- The Celery worker (§5) is required: it runs the manager-triggered lottery draw and sends every
  transactional email. Without it `PUT /concerts/lottery-draw/{id}` returns "scheduled" but the
  draw never runs, and no email is ever delivered.
- `app/cache/redis_client.py` has no password/TLS support (§4), so Redis has to be reachable over
  Render's internal network.
- IP-based rate limits are only as good as `TRUSTED_PROXY_HOPS` (§7): it has to be measured on the
  live deployment and re-measured when the proxy setup changes.
- During a Redis outage the site keeps working from Postgres, but transactional emails sent in
  that window are lost (logged, not retried) and the lottery draw can't be triggered (503).
- The PayPal webhook path has never received a real delivery, and the decline path hasn't been
  exercised against a real declined payment (`docs/project_status.md` §7).
- On Render's free tier the API sleeps after 15 minutes without traffic. Waking it takes about a
  minute, and Render can refuse to, answering 429 with `x-render-routing: hibernate-rate-limited`
  before the request reaches the app. That 429 isn't the app's own rate limit, which returns JSON.

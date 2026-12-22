# Benchmark

A small load-test tool for the API: real concurrent traffic, latency percentiles per HTTP status,
and correctness checks that make the run fail when the API misbehaves under load. It complements
the test suite, which proves behaviour one request (or one race) at a time.

| File | What it does |
|---|---|
| `bench.py` | The runner: scenarios, an `asyncio.Semaphore`-gated worker pool on one `httpx.AsyncClient`, per-status percentiles, the checks |
| `seed_bench.py` | `seed`: one isolated scenario (concert, direct-sale tier, product, N fans with minted tokens) written to `plan.json`; `check`: the tier's numbers read back from the database |
| `run_local.sh` | Everything end to end against a throwaway local stack |

## Run it

```sh
docker compose up -d postgres redis
benchmark/run_local.sh            # fans=200 seats=25 concurrency=50 duration=20
benchmark/run_local.sh 40 25 50 10
```

`run_local.sh` creates `<DATABASE_NAME>_bench` from empty (dropping the previous one), starts the API
in its own container on the compose network (no host port, `uvicorn` without `--reload`), seeds,
runs every scenario, checks the database, and writes the API's log to `benchmark/last-api.log`.
`plan.json` (live tokens) and `last-api.log` are gitignored; the script deletes `plan.json` at the end.

The API under test runs with `TRUSTED_PROXY_HOPS=1`, so `--spoof-ips` can give each simulated
visitor its own `X-Forwarded-For` and the per-IP rate limits behave as they would for a crowd. Never
use `--spoof-ips` against production: the real proxy chain decides the client IP there.

## Scenarios

| Scenario | Shape | Passes when |
|---|---|---|
| `rate_limit` | 5 workers on `GET /products/store-page` from one fresh client IP | exactly the budget (30) succeeds, the rest are 429 |
| `cached_reads` | timed loop over events page, concert detail, store page, product detail | (no check; read the latency) |
| `product_store` | timed loop on the store page only | (no check) |
| `checkout_contention` | every seeded fan buys one seat of the same tier at the same instant (a barrier releases them together) | purchases = `min(seats, fans)`, everyone else gets `sold_out`, nothing else |

Then `seed_bench.py check` confirms from the database that paid tickets = `sold_quantity` ≤ seats.

## Baseline (2026-12-08, one container on a laptop, not a capacity number)

| Scenario | Result |
|---|---|
| `rate_limit` | 30 allowed, 11,984 × 429; a 429 costs ~2 ms (p50) |
| `cached_reads`, 50 workers, rotating IPs | 646 req/s, p50 57 ms, p99 302 ms, 0 errors |
| `checkout_contention`, 40 fans, 25 seats | 25 bought, 15 `sold_out`, p99 263 ms; database consistent |
| `checkout_contention`, 100+ fans | failed before #38 was fixed (500s after 10 s); now 100 / 200 / 400 fans all succeed, p99 0.67 / 1.13 / 1.90 s |

No run oversold: the tier's row lock holds even when the API stalls.

## Finding: the API stalled past ~50 simultaneous authenticated requests (`docs/bugs.md` #38, fixed)

During the stall, every connection in the pool is `idle in transaction` with the auth dependency's
`SELECT users` as its last statement. A request authenticates in one worker thread, the session keeps
that connection, and the route handler then needs a *second* worker thread. With threads (40) + pool
connections (10) or more requests in flight, every thread is waiting for a connection that is held by
a request waiting for a thread. Nothing moves until `pool_timeout` (10 s) fails the waiters with 500.
A larger pool only moves the threshold (pool 50: still 40 of 100 failed).

Fixed by admission control (`app/middleware/concurrency_limit.py`, `docs/project_status.md` item 72):
in-flight requests stay below the thread count, so a request holding a connection always finds a
thread. To see the old failure, run with the cap off: add `-e MAX_CONCURRENT_REQUESTS=1000` to
`ENV` in `run_local.sh`, run `benchmark/run_local.sh 100 1000 50 5`, then
`grep -c "QueuePool limit" benchmark/last-api.log`.

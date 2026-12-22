#!/bin/sh
# Run the benchmark suite against a throwaway local stack, end to end:
#   1. a scratch database <DATABASE_NAME>_bench, dropped and migrated from empty
#   2. the API in its own container on the compose network (no host port), uvicorn without
#      --reload, TRUSTED_PROXY_HOPS=1 so --spoof-ips can simulate many clients, and Celery on
#      broker DB 3 so checkout emails don't pile up in the dev queue
#   3. seed_bench.py, then every scenario, then the database check
# Needs `docker compose up -d postgres redis` and the app image built. Usage:
#   benchmark/run_local.sh [fans] [seats] [concurrency] [duration]
set -eu
cd "$(dirname "$0")/.."
FANS=${1:-200}
SEATS=${2:-25}
CONCURRENCY=${3:-50}
DURATION=${4:-20}
API=idolly-bench-api
# docker compose run parses .env like the app does (docker run --env-file would keep its quotes),
# joins the compose network, and publishes no host port.
COMPOSE_RUN="docker compose run --rm --no-deps -T"

BENCH_DB_URL=$($COMPOSE_RUN app python -c \
  "import os; from sqlalchemy.engine import make_url; u = make_url(os.environ['DATABASE_URL']); print(u.set(database=u.database + '_bench').render_as_string(hide_password=False))" 2>/dev/null)
ENV="-e DATABASE_URL=$BENCH_DB_URL -e TRUSTED_PROXY_HOPS=1 -e CELERY_BROKER_DB=3"
RUN="$COMPOSE_RUN $ENV app"

cleanup() {
  docker logs "$API" > benchmark/last-api.log 2>&1 || true  # the API's own errors, for a failed check
  docker rm -f "$API" >/dev/null 2>&1 || true
}
trap cleanup EXIT INT TERM

echo "== fresh benchmark database"
$RUN python -c "
import os, sqlalchemy
u = sqlalchemy.engine.make_url(os.environ['DATABASE_URL'])
assert u.database.endswith('_bench')
e = sqlalchemy.create_engine(u.set(database='postgres'), isolation_level='AUTOCOMMIT')
with e.connect() as c:
    c.execute(sqlalchemy.text(f'DROP DATABASE IF EXISTS \"{u.database}\" WITH (FORCE)'))
    c.execute(sqlalchemy.text(f'CREATE DATABASE \"{u.database}\"'))
" 2>/dev/null
$RUN python -m alembic upgrade head >/dev/null 2>&1

echo "== API container"
cleanup
docker compose run -d --no-deps --name "$API" $ENV app \
  uvicorn main:app --host 0.0.0.0 --port 8000 --log-level warning >/dev/null 2>&1
$RUN python -c "
import time, httpx
for _ in range(60):
    try:
        httpx.get('http://$API:8000/'); break
    except httpx.HTTPError: time.sleep(0.5)
else: raise SystemExit('API did not start')" 2>/dev/null

echo "== seed: $FANS fans, $SEATS seats"
$RUN python benchmark/seed_bench.py seed --fans "$FANS" --seats "$SEATS" --out benchmark/plan.json 2>/dev/null

B="python benchmark/bench.py --base-url http://$API:8000"
STATUS=0
# Lightest first: a checkout spike past ~50 requests stalls the API for 10 s+ (docs/bugs.md #38),
# which would distort anything measured right after it.
$RUN $B --scenario rate_limit --concurrency 5 --duration 5 || STATUS=1
$RUN $B --scenario cached_reads --plan benchmark/plan.json --concurrency "$CONCURRENCY" --duration "$DURATION" --spoof-ips || STATUS=1
$RUN $B --scenario checkout_contention --plan benchmark/plan.json --concurrency "$CONCURRENCY" || STATUS=1
$RUN python benchmark/seed_bench.py check --plan benchmark/plan.json || STATUS=1
rm -f benchmark/plan.json  # it holds live access tokens
exit $STATUS

"""Load-test / benchmark tool for the i-dolly API.

    python benchmark/bench.py --scenario cached_reads --concurrency 50 --duration 30 --spoof-ips
    python benchmark/bench.py --scenario checkout_contention --plan benchmark/plan.json
    python benchmark/bench.py --scenario rate_limit --duration 5

Scenarios:
  - product_store / cached_reads: timed loops of GETs on cached public pages; latency by status.
  - checkout_contention: one shot. Every seeded fan tries to buy the same direct-sale tier at
    once (more fans than seats). Exactly `seats` purchases may succeed and the rest must be
    `sold_out`; anything else is a correctness failure and the tool exits non-zero.
  - rate_limit: hammer one IP-limited route from one client and check the limiter lets exactly its
    budget through.

Design: an asyncio.Semaphore-gated worker pool sharing one httpx.AsyncClient, percentiles
computed per HTTP status at the end (a blended p99 mixing 200s and 429s means nothing; see
docs/project_status.md item 46). Seed first with benchmark/seed_bench.py, which also writes the
plan file the id-dependent scenarios read. Run against a local or staging server only; see
benchmark/README.md for the setup and why --spoof-ips needs TRUSTED_PROXY_HOPS=1.
"""

import argparse
import asyncio
import csv
import json
import math
import random
import sys
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import httpx

BASE_URL = "http://localhost:8000"


# ---------------------------------------------------------------------------
# Scenario definitions
# ---------------------------------------------------------------------------
# A timed scenario is a list of requests one virtual user performs in a loop. Paths may contain
# {placeholders} filled from the seed plan (benchmark/plan.json).
SCENARIOS: dict[str, list[dict]] = {
    # GET /products/store-page is Redis-cached and rate_limit(30, 60, ip_key)-gated. Without
    # --spoof-ips every worker shares one IP budget, so run it short or spoof IPs.
    "product_store": [
        {"method": "GET", "path": "/products/store-page"},
    ],
    # The public, cached read path a fan walks: events list, a concert, the store, a product.
    "cached_reads": [
        {"method": "GET", "path": "/concerts/events-page"},
        {"method": "GET", "path": "/concerts/{concert_id}/detail"},
        {"method": "GET", "path": "/products/store-page"},
        {"method": "GET", "path": "/products/{product_id}/detail"},
    ],
    # One route, one client IP: the limiter should allow exactly `budget` per window.
    "rate_limit": [
        {"method": "GET", "path": "/products/store-page", "budget": 30},
    ],
}
ONE_SHOT = {"checkout_contention"}
NEEDS_PLAN = {"cached_reads", "checkout_contention"}


def expand(scenario: list[dict], plan: dict | None) -> list[dict]:
    """Fill {placeholders} in each step's path from the plan; fail early on a missing key."""
    values = plan or {}
    steps = []
    for step in scenario:
        try:
            steps.append({**step, "path": step["path"].format(**values)})
        except KeyError as missing:
            raise SystemExit(f"scenario needs {missing} from the plan: run seed_bench.py and pass --plan") from None
    return steps


def spoofed_ip(n: int) -> str:
    """A client IP for X-Forwarded-For, distinct for each n below 2**24 (10.0.0.0/8, never routable)."""
    n %= 1 << 24
    return f"10.{(n >> 16) & 255}.{(n >> 8) & 255}.{n & 255}"


# ---------------------------------------------------------------------------
# Result tracking
# ---------------------------------------------------------------------------
@dataclass
class RequestRecord:
    timestamp: float  # time.time(), for the CSV / "when did the slow one happen" question
    status: int
    latency_ms: float
    code: str | None = None  # the API's error code ({"code": ...}), when there is one


def _percentiles(sorted_data: list[float]) -> dict:
    return {
        "count": len(sorted_data),
        "p50": _percentile(sorted_data, 50),
        "p90": _percentile(sorted_data, 90),
        "p99": _percentile(sorted_data, 99),
        "max": sorted_data[-1] if sorted_data else None,
    }


@dataclass
class Results:
    records: list[RequestRecord] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)
    finished: float | None = None

    def record(self, status: int, elapsed_ms: float, code: str | None = None) -> None:
        self.records.append(RequestRecord(time.time(), status, elapsed_ms, code))

    def summary(self) -> dict:
        # Blended (all statuses together) — kept for a quick glance, but see per_status below: a
        # run mixing 200s and 429s makes this number mostly meaningless (docs/project_status.md
        # item 46).
        overall = sorted(r.latency_ms for r in self.records)

        by_status: dict[int, list[float]] = {}
        codes: dict[str, int] = {}
        for r in self.records:
            by_status.setdefault(r.status, []).append(r.latency_ms)
            if r.code:
                codes[r.code] = codes.get(r.code, 0) + 1

        elapsed = (self.finished or time.monotonic()) - self.started
        return {
            **_percentiles(overall),
            "throughput_rps": len(self.records) / elapsed if elapsed > 0 else 0.0,
            "status_counts": {status: len(lats) for status, lats in by_status.items()},
            "code_counts": codes,
            "per_status": {status: _percentiles(sorted(lats)) for status, lats in by_status.items()},
            "errors": len(self.errors),
        }


def _percentile(sorted_data: list[float], pct: float) -> float | None:
    """Nearest-rank percentile. statistics.quantiles(n=100) misbehaves with small samples (e.g. 5
    requests against a 5/60s rate-limited route) — this stays correct at any sample size, which
    matters more here than interpolation precision."""
    if not sorted_data:
        return None
    # Rank = ceil(p/100 * n), 1-based. Not round(): Python rounds half to even, which under-reports
    # (p50 of five samples would be the 2nd instead of the 3rd).
    index = max(0, math.ceil(pct / 100 * len(sorted_data)) - 1)
    return sorted_data[min(index, len(sorted_data) - 1)]


def _error_code(resp: httpx.Response) -> str | None:
    if resp.status_code < 400:
        return None
    try:
        return resp.json().get("code")
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# Auth
# ---------------------------------------------------------------------------
async def login(client: httpx.AsyncClient, email: str, password: str) -> str:
    """Log in once and return the access token, for a server you didn't seed with seed_bench.py.

    Call it once per virtual user and reuse the token for every request: POST /account/login is
    rate-limited (10/min per IP), so logging in per request would measure the limiter."""
    resp = await client.post("/account/login", data={"username": email, "password": password})
    resp.raise_for_status()
    return resp.json()["access_token"]


# ---------------------------------------------------------------------------
# Timed scenarios
# ---------------------------------------------------------------------------
async def worker(
    worker_id: int,
    client: httpx.AsyncClient,
    semaphore: asyncio.Semaphore,
    scenario: list[dict],
    stop_at: float,
    results: Results,
    token: str | None = None,
    client_ip: str | None = None,
    rotate_ips: bool = False,
) -> None:
    """Loop through the scenario's requests until stop_at, gated by semaphore.

    client_ip: one fixed X-Forwarded-For for this worker. rotate_ips: a new one on every pass
    through the scenario, so each pass looks like a different visitor (a real crowd, rather than
    `concurrency` users each burning through their own per-IP budget)."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    if client_ip:
        headers["X-Forwarded-For"] = client_ip
    iteration = 0
    while time.monotonic() < stop_at:
        if rotate_ips:
            headers["X-Forwarded-For"] = spoofed_ip(worker_id * 100_003 + iteration)
        iteration += 1
        for step in scenario:
            if time.monotonic() >= stop_at:
                return
            async with semaphore:
                start = time.perf_counter()
                try:
                    resp = await client.request(step["method"], step["path"], headers=headers)
                    elapsed_ms = (time.perf_counter() - start) * 1000
                    results.record(resp.status_code, elapsed_ms, _error_code(resp))
                except httpx.HTTPError as exc:
                    # Network-level failure (timeout, connection reset) — distinct from a 4xx/5xx
                    # response, which still counts via results.record above.
                    results.errors.append(f"{type(exc).__name__}: {exc}")


async def run_scenario(
    scenario_name: str,
    concurrency: int,
    duration: float,
    base_url: str,
    plan: dict | None = None,
    spoof_ips: bool = False,
) -> Results:
    scenario = expand(SCENARIOS[scenario_name], plan)
    results = Results()
    semaphore = asyncio.Semaphore(concurrency)
    stop_at = time.monotonic() + duration

    # Pool at least as large as the concurrency, so the pool itself isn't what gets measured.
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(base_url=base_url, limits=limits, timeout=10.0) as client:
        # rate_limit: every worker is the same, fresh client, so earlier runs' counters don't count.
        shared_ip = spoofed_ip(random.randrange(1 << 24)) if scenario_name == "rate_limit" else None
        tasks = [
            worker(i, client, semaphore, scenario, stop_at, results,
                   client_ip=shared_ip, rotate_ips=spoof_ips and shared_ip is None)
            for i in range(concurrency)
        ]
        await asyncio.gather(*tasks)
    results.finished = time.monotonic()
    return results


# ---------------------------------------------------------------------------
# Checkout contention (one shot)
# ---------------------------------------------------------------------------
async def run_checkout_contention(base_url: str, plan: dict, concurrency: int) -> Results:
    """Every fan in the plan tries to buy one seat of the same tier at the same moment.

    A barrier (asyncio.Event) holds every request until all are ready, so they really arrive
    together and contend for the tier's row lock instead of trickling in."""
    results = Results()
    fans = plan["fans"]
    limits = httpx.Limits(max_connections=max(concurrency, len(fans)), max_keepalive_connections=concurrency)
    go = asyncio.Event()

    async with httpx.AsyncClient(base_url=base_url, limits=limits, timeout=30.0) as client:
        async def buy(i: int, fan: dict) -> None:
            body = {"ticket_type_id": plan["ticket_type_id"], "amount": plan["ticket_amount"],
                    "gateway": "mock", "simulate_succ": True, "idempotency_key": str(uuid.uuid4())}
            headers = {"Authorization": f"Bearer {fan['token']}", "X-Forwarded-For": spoofed_ip(i + 1)}
            await go.wait()
            start = time.perf_counter()
            try:
                resp = await client.post("/tickets/checkout", json=body, headers=headers)
                results.record(resp.status_code, (time.perf_counter() - start) * 1000, _error_code(resp))
            except httpx.HTTPError as exc:
                results.errors.append(f"{type(exc).__name__}: {exc}")

        tasks = [asyncio.create_task(buy(i, fan)) for i, fan in enumerate(fans)]
        await asyncio.sleep(0.2)  # let every task reach the barrier
        results.started = time.monotonic()
        go.set()
        await asyncio.gather(*tasks)
    results.finished = time.monotonic()
    return results


def check_contention(summary: dict, seats: int, attempts: int) -> list[str]:
    """What must hold after a checkout_contention run. Returns the violations (empty = correct)."""
    problems = []
    bought = summary["status_counts"].get(200, 0)
    sold_out = summary["code_counts"].get("sold_out", 0)
    if bought > seats:
        problems.append(f"oversold: {bought} purchases for {seats} seats")
    if bought < min(seats, attempts):
        problems.append(f"undersold: {bought} purchases, {min(seats, attempts)} expected")
    if bought + sold_out != attempts:
        other = {s: n for s, n in summary["status_counts"].items() if s != 200}
        problems.append(f"{attempts - bought - sold_out} requests neither bought nor got sold_out: {other}, "
                        f"codes {summary['code_counts']}, network errors {summary['errors']}")
    return problems


def check_rate_limit(summary: dict, budget: int) -> list[str]:
    """One client IP must get exactly `budget` successes per window, then 429s."""
    allowed = summary["status_counts"].get(200, 0)
    limited = summary["status_counts"].get(429, 0)
    problems = []
    if allowed != budget:
        problems.append(f"{allowed} requests allowed, budget is {budget}")
    if limited == 0:
        problems.append("no 429s: the limiter never fired (run longer, or the budget is higher than the load)")
    return problems


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
def write_csv(results: Results, path: str) -> None:
    with open(path, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["timestamp", "status", "latency_ms", "code"])
        for r in results.records:
            writer.writerow([r.timestamp, r.status, r.latency_ms, r.code or ""])


def print_summary(name: str, summary: dict) -> None:
    print(f"\n=== {name} ===")
    print(f"requests:     {summary['count']}  ({summary['throughput_rps']:.1f} req/s)")
    if summary["count"]:
        print(f"blended p50/p90/p99: {summary['p50']:.1f} / {summary['p90']:.1f} / {summary['p99']:.1f} ms  (max {summary['max']:.1f} ms)")
    print(f"status codes: {summary['status_counts']}")
    if summary["code_counts"]:
        print(f"error codes:  {summary['code_counts']}")
    print("per-status latency:")
    for status, stats in sorted(summary["per_status"].items()):
        if stats["count"]:
            print(f"  {status}: n={stats['count']:<5} p50/p90/p99 = {stats['p50']:.1f} / {stats['p90']:.1f} / {stats['p99']:.1f} ms  (max {stats['max']:.1f} ms)")
    print(f"errors:       {summary['errors']}")


def main() -> None:
    parser = argparse.ArgumentParser(description="i-dolly API benchmark tool")
    parser.add_argument("--scenario", required=True, choices=[*SCENARIOS, *ONE_SHOT])
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--duration", type=float, default=30.0, help="seconds (timed scenarios)")
    parser.add_argument("--base-url", default=BASE_URL)
    parser.add_argument("--plan", default=None, help="plan JSON written by seed_bench.py")
    parser.add_argument("--spoof-ips", action="store_true",
                        help="give each virtual user its own X-Forwarded-For (server needs TRUSTED_PROXY_HOPS=1)")
    parser.add_argument("--csv-out", default=None)
    args = parser.parse_args()

    plan = json.loads(Path(args.plan).read_text()) if args.plan else None
    if args.scenario in NEEDS_PLAN and plan is None:
        raise SystemExit(f"{args.scenario} needs --plan (python benchmark/seed_bench.py seed)")

    if args.scenario == "checkout_contention":
        results = asyncio.run(run_checkout_contention(args.base_url, plan, args.concurrency))
        problems = check_contention(results.summary(), plan["seats"], len(plan["fans"]))
    else:
        results = asyncio.run(run_scenario(args.scenario, args.concurrency, args.duration, args.base_url,
                                           plan, args.spoof_ips))
        problems = (check_rate_limit(results.summary(), SCENARIOS["rate_limit"][0]["budget"])
                    if args.scenario == "rate_limit" else [])

    print_summary(args.scenario, results.summary())
    if args.csv_out:
        write_csv(results, args.csv_out)
        print(f"raw latencies written to {args.csv_out}")
    if problems:
        print("\nFAILED checks:")
        for problem in problems:
            print(f"  - {problem}")
        sys.exit(1)
    if args.scenario in ONE_SHOT or args.scenario == "rate_limit":
        print("\nchecks passed")


if __name__ == "__main__":
    main()

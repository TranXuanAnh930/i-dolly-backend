import asyncio
import sys
from pathlib import Path

import httpx
import pytest

# benchmark/ is a script directory, not a package.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "benchmark"))
import bench  # noqa: E402

# ───────────────────────────────────────────────────────────────
# benchmark/bench.py's own logic, without a server: percentiles, the per-status summary, plan
# placeholders, spoofed IPs, the correctness checks, and both runners against an in-process fake
# API (httpx.MockTransport).
# ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize("data, pct, expected", [
    ([], 50, None),
    ([7.0], 99, 7.0),
    ([1.0, 2.0, 3.0, 4.0, 5.0], 50, 3.0),
    ([1.0, 2.0, 3.0, 4.0, 5.0], 90, 5.0),
    (list(map(float, range(1, 101))), 99, 99.0),
])
def test_nearest_rank_percentile(data, pct, expected):
    assert bench._percentile(data, pct) == expected


def test_summary_splits_latency_by_status_and_counts_error_codes():
    results = bench.Results()
    for ms in (10, 20, 30):
        results.record(200, ms)
    results.record(429, 1, "rate_limited")
    results.record(429, 2, "rate_limited")
    results.errors.append("ConnectTimeout")

    summary = results.summary()

    assert summary["status_counts"] == {200: 3, 429: 2}
    assert summary["code_counts"] == {"rate_limited": 2}
    assert summary["per_status"][200]["p50"] == 20
    assert summary["per_status"][429]["max"] == 2
    assert summary["errors"] == 1


def test_expand_fills_placeholders_from_the_plan():
    steps = bench.expand([{"method": "GET", "path": "/concerts/{concert_id}/detail"}], {"concert_id": "c-1"})
    assert steps == [{"method": "GET", "path": "/concerts/c-1/detail"}]


def test_expand_fails_clearly_without_the_plan():
    with pytest.raises(SystemExit, match="concert_id"):
        bench.expand([{"method": "GET", "path": "/concerts/{concert_id}/detail"}], None)


def test_spoofed_ips_are_private_and_distinct():
    ips = {bench.spoofed_ip(n) for n in range(5000)}
    assert len(ips) == 5000
    assert all(ip.startswith("10.") for ip in ips)


# ─── the correctness checks ─────────────────────────────────────

def summary_of(status_counts, code_counts=None, errors=0):
    return {"status_counts": status_counts, "code_counts": code_counts or {}, "errors": errors}


@pytest.mark.parametrize("summary, problems", [
    (summary_of({200: 25, 400: 15}, {"sold_out": 15}), []),
    (summary_of({200: 26, 400: 14}, {"sold_out": 14}), ["oversold"]),
    (summary_of({200: 20, 400: 20}, {"sold_out": 20}), ["undersold"]),
    (summary_of({200: 25, 500: 15}, {"internal_error": 15}), ["neither bought nor got sold_out"]),
    (summary_of({200: 25}, errors=15), ["neither bought nor got sold_out"]),
])
def test_check_contention(summary, problems):
    found = bench.check_contention(summary, seats=25, attempts=40)
    assert [p for p in problems if not any(p in f for f in found)] == []
    assert len(found) == len(problems)


def test_check_contention_with_fewer_buyers_than_seats():
    assert bench.check_contention(summary_of({200: 10}), seats=25, attempts=10) == []


@pytest.mark.parametrize("counts, ok", [({200: 30, 429: 100}, True), ({200: 31, 429: 99}, False), ({200: 12}, False)])
def test_check_rate_limit(counts, ok):
    assert (bench.check_rate_limit(summary_of(counts), budget=30) == []) is ok


# ─── the runners, against a fake API ────────────────────────────

class FakeApi:
    """Sells `seats` tickets once each, like the real tier lock; records the client IPs it saw."""

    def __init__(self, seats=0):
        self.seats = seats
        self.ips = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.ips.append(request.headers.get("x-forwarded-for"))
        if request.url.path == "/tickets/checkout":
            if self.seats > 0:
                self.seats -= 1
                return httpx.Response(200, json={"status": "paid"})
            return httpx.Response(400, json={"detail": "No tickets left", "code": "sold_out"})
        return httpx.Response(200, json={})


@pytest.fixture
def fake_api(monkeypatch):
    api = FakeApi(seats=5)
    real_client = httpx.AsyncClient
    monkeypatch.setattr(bench.httpx, "AsyncClient",
                        lambda **kw: real_client(transport=httpx.MockTransport(api), **{k: v for k, v in kw.items() if k != "limits"}))
    return api


def test_checkout_contention_against_a_fake_api(fake_api):
    plan = {"ticket_type_id": "t-1", "ticket_amount": 5500, "seats": 5,
            "fans": [{"id": f"u{i}", "token": "tok"} for i in range(12)]}

    results = asyncio.run(bench.run_checkout_contention("http://api", plan, concurrency=12))

    summary = results.summary()
    assert summary["status_counts"] == {200: 5, 400: 7}
    assert bench.check_contention(summary, seats=5, attempts=12) == []
    assert len(set(fake_api.ips)) == 12  # one client IP per buyer


def test_rotating_ips_give_each_pass_a_new_visitor(fake_api):
    asyncio.run(bench.run_scenario("product_store", concurrency=3, duration=0.3,
                                   base_url="http://api", spoof_ips=True))
    assert len(fake_api.ips) > 3
    assert len(set(fake_api.ips)) == len(fake_api.ips)


def test_rate_limit_uses_one_fresh_ip_for_every_worker(fake_api):
    asyncio.run(bench.run_scenario("rate_limit", concurrency=3, duration=0.2, base_url="http://api"))
    assert len(set(fake_api.ips)) == 1

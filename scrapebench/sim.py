"""Discrete-time simulation of one crawl strategy over a scenario.

Each source's real changes come from a seeded Poisson process that is identical for every
strategy, so strategies are compared against exactly the same world. Every request is
logged in the same shape a production scraper would log, which the audit tool reads.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from .model import GB, Scenario, Source

BLOCK_PAGE_BYTES = 2_000
LEAN_ASSET_SHARE = 0.15  # scripts/XHR a lean browser still needs once images/fonts/css are blocked


@dataclass
class RequestRow:
    ts: float
    source: str
    tier: str
    payload: str
    status: int  # 200, 304, 403
    bytes: int
    attempt: int
    usd: float
    content_hash: str = ""  # what a scraper would hash from the body; empty for 304/403


@dataclass
class Result:
    strategy: str
    rows: list[RequestRow] = field(default_factory=list)
    detect_latencies: list[float] = field(default_factory=list)
    fetches: int = 0
    successful_fetches: int = 0
    changes_total: int = 0
    changes_undetected: int = 0
    violations: list[str] = field(default_factory=list)
    skipped_disallowed: list[str] = field(default_factory=list)


def change_times(scn: Scenario, src: Source) -> list[float]:
    rng = random.Random(f"{scn.seed}:changes:{src.id}")
    t, out = 0.0, []
    while True:
        t += rng.expovariate(1 / src.mean_change_interval_s)
        if t >= scn.duration_s:
            return out
        out.append(t)


def payload_bytes(src: Source, payload: str) -> int:
    if payload == "json":
        return src.json_bytes or src.html_bytes
    if payload == "browser_full":
        return src.html_bytes + src.asset_bytes
    if payload == "browser_lean":
        return src.html_bytes + int(src.asset_bytes * LEAN_ASSET_SHARE)
    return src.html_bytes


def simulate(scn: Scenario, strategy) -> Result:
    res = Result(strategy=strategy.name)
    for src in scn.sources:
        if not src.robots_allowed and strategy.respects_limits():
            res.skipped_disallowed.append(src.id)
            continue
        if not src.robots_allowed:
            res.violations.append(f"{src.id}: automated access disallowed but crawled")
        _simulate_source(scn, strategy, src, res)
    return res


def _simulate_source(scn: Scenario, strategy, src: Source, res: Result) -> None:
    changes = change_times(scn, src)
    res.changes_total += len(changes)
    rng = random.Random(f"{scn.seed}:fetch:{src.id}")  # same draws for every strategy
    state: dict = {}
    # Stagger the first fetch so sources don't all fire at t=0.
    t = rng.uniform(0, strategy.next_interval(src, state))
    seen_version = 0  # number of changes already observed
    has_copy = False  # we hold a previous copy (needed for a conditional request)
    last_success_t = 0.0
    prev_fetch_t: float | None = None

    while t < scn.duration_s:
        if prev_fetch_t is not None and t - prev_fetch_t < src.permitted_min_interval_s - 1e-6:
            res.violations.append(
                f"{src.id}: polled after {t - prev_fetch_t:.0f}s, permitted minimum "
                f"{src.permitted_min_interval_s:.0f}s"
            )
        prev_fetch_t = fetch_start = t
        res.fetches += 1
        version_now = sum(1 for c in changes if c <= t)
        success = False

        for attempt in range(strategy.max_retries + 1):
            plan = strategy.plan(src, attempt, state)
            tier = scn.tiers[plan.tier]
            blocked = rng.random() < src.block_rate.get(plan.tier, 0.0)
            strategy.on_result(src, state, plan.tier, blocked)
            if blocked:
                status, total = 403, scn.headers_bytes + BLOCK_PAGE_BYTES
            elif plan.conditional and has_copy and version_now == seen_version:
                status, total = 304, scn.not_modified_bytes  # headers only
            else:
                status, total = 200, scn.headers_bytes + payload_bytes(src, plan.payload)
            res.rows.append(
                RequestRow(t, src.id, plan.tier, plan.payload, status, total, attempt,
                           total / GB * tier.usd_per_gb,
                           f"{src.id}:v{version_now}" if status == 200 else "")
            )
            t += tier.latency_s
            if not blocked:
                success = True
                break
            t += strategy.retry_delay(attempt)

        if success:
            res.successful_fetches += 1
            has_copy = True
            changed = version_now > seen_version
            if changed:
                for c in changes[seen_version:version_now]:
                    res.detect_latencies.append(t - c)
                seen_version = version_now
            if hasattr(strategy, "observe_poll") and last_success_t:
                strategy.observe_poll(state, fetch_start - last_success_t, changed)
            last_success_t = fetch_start

        t = max(t, fetch_start + strategy.next_interval(src, state))

    res.changes_undetected += len(changes) - seen_version

import math
import random
from collections import defaultdict
from dataclasses import replace
from pathlib import Path

import pytest

from scrapebench.cli import bench
from scrapebench.metrics import percentile, summarize
from scrapebench.model import load_scenario
from scrapebench.sim import change_times, simulate
from scrapebench.strategies import Baseline, Optimized

SCENARIO = Path(__file__).parent.parent / "scenarios" / "marketplace.json"


@pytest.fixture(scope="module")
def scn():
    return load_scenario(SCENARIO)


@pytest.fixture(scope="module")
def runs(scn):
    return {
        "as_found": simulate(scn, Baseline()),
        "compliant": simulate(scn, Baseline(name="baseline-compliant", compliant=True)),
        "optimized": simulate(scn, Optimized()),
    }


def test_scenario_shape(scn):
    assert len(scn.sources) == 40
    disallowed = [s.id for s in scn.sources if not s.robots_allowed]
    assert disallowed == ["catalogue-08", "catalogue-16"]


def test_every_strategy_faces_the_same_world(scn):
    src = scn.sources[0]
    assert change_times(scn, src) == change_times(scn, src)
    a = simulate(scn, Baseline(compliant=True))
    b = simulate(scn, Optimized())
    assert a.changes_total == b.changes_total


def scheduled_gaps(res):
    starts = defaultdict(list)
    for r in res.rows:
        if r.attempt == 0:
            starts[r.source].append(r.ts)
    return {k: [b - a for a, b in zip(v, v[1:])] for k, v in starts.items()}


def test_optimized_never_polls_faster_than_permitted(scn, runs):
    floors = {s.id: s.permitted_min_interval_s for s in scn.sources}
    for source, gaps in scheduled_gaps(runs["optimized"]).items():
        assert min(gaps) >= floors[source] - 1e-6, source
    assert runs["optimized"].violations == []


def test_disallowed_sources_are_never_requested(runs):
    crawled = {r.source for r in runs["optimized"].rows}
    assert not crawled & {"catalogue-08", "catalogue-16"}
    assert runs["optimized"].skipped_disallowed == ["catalogue-08", "catalogue-16"]


def test_as_found_baseline_is_flagged(runs):
    v = runs["as_found"].violations
    assert any("disallowed" in x for x in v)
    assert any("permitted minimum" in x for x in v)


def test_headline_cost_and_detection(runs):
    fair, opt = summarize(runs["compliant"]), summarize(runs["optimized"])
    assert opt["usd_per_1k_successful_fetches"] < 0.2 * fair["usd_per_1k_successful_fetches"]
    assert opt["kb_per_fetch"] < 0.2 * fair["kb_per_fetch"]
    assert opt["detect_p50_min"] < 0.5 * fair["detect_p50_min"]
    assert opt["detect_p95_min"] <= 1.25 * fair["detect_p95_min"], "tail detection must not regress much"
    assert opt["changes_detected_share"] >= fair["changes_detected_share"]


@pytest.mark.parametrize("lever, metric, worse", [
    ({"use_json": False}, "total_usd", "higher"),
    ({"lean_browser": False}, "kb_per_fetch", "higher"),
    ({"tiering": False}, "total_usd", "higher"),
    ({"conditional": False}, "kb_per_fetch", "higher"),
    ({"adaptive": False}, "detect_p50_min", "higher"),
])
def test_each_lever_earns_its_place(scn, runs, lever, metric, worse):
    full = summarize(runs["optimized"])
    without = summarize(simulate(scn, replace(Optimized(), name="ablation", **lever)))
    assert without[metric] > full[metric], (lever, without[metric], full[metric])


def test_304s_only_for_unchanged_pages_and_cost_headers_only(scn, runs):
    rows = runs["optimized"].rows
    nm = [r for r in rows if r.status == 304]
    assert nm, "conditional requests should produce 304s"
    assert all(r.bytes == scn.not_modified_bytes for r in nm)
    by_id = {s.id: s for s in scn.sources}
    assert all(by_id[r.source].supports_conditional for r in nm)


def test_retries_are_capped(runs):
    assert max(r.attempt for r in runs["optimized"].rows) <= Optimized().max_retries


def test_change_rate_estimator_recovers_true_rate():
    """Poll a Poisson source every 10 min; the estimator should land near the true rate
    even though several changes often fall between polls."""
    rng = random.Random(1)
    true_rate = 1 / 900  # one change per 15 minutes
    interval = 600
    state: dict = {}
    for _ in range(2000):
        changed = rng.random() < 1 - math.exp(-true_rate * interval)
        Optimized().observe_poll(state, interval, changed)
    est = Optimized.estimated_change_rate(state)
    assert abs(est - true_rate) / true_rate < 0.1


def test_percentile():
    assert percentile([1, 2, 3, 4], 50) == 2.5
    assert percentile([], 50) is None


def test_bench_writes_report_and_log(tmp_path):
    report = bench(str(SCENARIO), str(tmp_path))
    assert (tmp_path / "REPORT.md").read_text().startswith("# Benchmark")
    assert (tmp_path / "baseline_requests.csv").exists()
    assert report["optimized"]["limit_violations"] == 0

"""Command line: `bench` compares strategies on a scenario, `audit` reads a request log."""

from __future__ import annotations

import argparse
import csv
import dataclasses
import json
import sys
from pathlib import Path

from .audit import audit, read_log, render_markdown
from .metrics import compare, summarize
from .model import load_scenario
from .sim import simulate
from .strategies import Baseline, Optimized

ABLATIONS = {
    "no conditional requests": {"conditional": False},
    "no JSON endpoints": {"use_json": False},
    "no lean browser": {"lean_browser": False},
    "no proxy tiering": {"tiering": False},
    "no adaptive schedule": {"adaptive": False},
}


def write_log(rows, path: Path) -> None:
    with open(path, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow([fl.name for fl in dataclasses.fields(rows[0])])
        for r in rows:
            w.writerow(dataclasses.astuple(r))


def bench(scenario_path: str, out_dir: str) -> dict:
    scn = load_scenario(scenario_path)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    base_res = simulate(scn, Baseline())
    fair_res = simulate(scn, Baseline(name="baseline-compliant", compliant=True))
    opt_res = simulate(scn, Optimized())
    base, fair, opt = summarize(base_res), summarize(fair_res), summarize(opt_res)
    ablations = {}
    for label, kw in ABLATIONS.items():
        s = summarize(simulate(scn, dataclasses.replace(Optimized(), name=label, **kw)))
        ablations[label] = s

    write_log(base_res.rows, out / "baseline_requests.csv")
    report = {
        "scenario": scn.name,
        "baseline": base,
        "baseline_compliant": fair,
        "optimized": opt,
        "change_pct": compare(fair, opt),
        "ablations": ablations,
        "baseline_violations_sample": base_res.violations[:5],
        "optimized_violations": opt_res.violations,
        "skipped_disallowed": opt_res.skipped_disallowed,
    }
    (out / "results.json").write_text(json.dumps(report, indent=2))
    (out / "REPORT.md").write_text(render_bench(report))
    return report


def render_bench(r: dict) -> str:
    b, f, o, c = r["baseline"], r["baseline_compliant"], r["optimized"], r["change_pct"]
    rows = [
        ("Cost (USD, 24h)", "total_usd"),
        ("USD per 1k successful fetches", "usd_per_1k_successful_fetches"),
        ("Bandwidth (GB)", "total_gb"),
        ("KB per fetch", "kb_per_fetch"),
        ("Requests", "requests"),
        ("Request success rate", "request_success_rate"),
        ("Retries per success", "retries_per_success"),
        ("Time to detect change, p50 (min)", "detect_p50_min"),
        ("Time to detect change, p95 (min)", "detect_p95_min"),
        ("Changes detected", "changes_detected_share"),
        ("Rate-limit / robots violations", "limit_violations"),
    ]
    lines = [f"# Benchmark: {r['scenario']}", "",
             "Synthetic sources and prices. The point is the method and the relative effect, "
             "not the absolute dollars.", "",
             "- **Baseline (as found):** one 5-minute schedule for every source, residential proxies "
             "for everything, full browser loads, no conditional requests, up to 5 immediate retries.",
             "- **Baseline, schedule made compliant:** the same setup, but no source is polled faster "
             "than it permits and disallowed sources are skipped. This is the fair comparison.",
             "- **Optimized:** conditional requests, JSON endpoints, lean browser loads, datacenter "
             "first with per-source escalation, capped retries with backoff, adaptive schedules "
             "within each source's permitted rate.", "",
             "Change is optimized vs the compliant baseline.", "",
             "| Metric | Baseline (as found) | Baseline (compliant) | Optimized | Change |",
             "|---|---:|---:|---:|---:|"]
    for label, k in rows:
        ch = c.get(k)
        lines.append(f"| {label} | {b[k]} | {f[k]} | {o[k]} | {'' if ch is None else f'{ch:+.1f}%'} |")
    lines += ["", "## What each lever contributes", "",
              "Optimized with one lever switched off. A big jump means that lever matters.", "",
              "| Variant | USD | KB/fetch | Detect p50 (min) | Detect p95 (min) |", "|---|---:|---:|---:|---:|",
              f"| optimized (all levers) | {o['total_usd']} | {o['kb_per_fetch']} | {o['detect_p50_min']} | "
              f"{o['detect_p95_min']} |"]
    for label, s in r["ablations"].items():
        lines.append(f"| {label} | {s['total_usd']} | {s['kb_per_fetch']} | {s['detect_p50_min']} | "
                     f"{s['detect_p95_min']} |")
    lines += ["", "## Compliance", "",
              f"- Baseline violations: {b['limit_violations']} (e.g. "
              f"{'; '.join(r['baseline_violations_sample'][:2]) or 'none'})",
              f"- Optimized violations: {o['limit_violations']}",
              f"- Sources skipped because automated access is disallowed: "
              f"{', '.join(r['skipped_disallowed']) or 'none'}", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="scrapebench")
    sub = p.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("bench", help="compare baseline vs optimized on a scenario")
    b.add_argument("scenario")
    b.add_argument("--out", default="out")
    a = sub.add_parser("audit", help="audit a request log CSV")
    a.add_argument("log")
    a.add_argument("--price", action="append", default=[], help="tier=USD_PER_GB, repeatable")
    a.add_argument("--out", default=None)
    args = p.parse_args(argv)

    if args.cmd == "bench":
        r = bench(args.scenario, args.out)
        print(render_bench(r))
    else:
        prices = {k: float(v) for k, v in (x.split("=", 1) for x in args.price)}
        md = render_markdown(audit(read_log(args.log, prices)))
        if args.out:
            Path(args.out).write_text(md)
        print(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())

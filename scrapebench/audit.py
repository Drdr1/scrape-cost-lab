"""Audit an existing scraper's request log and rank where the money goes.

Input: a CSV with one row per HTTP request, the shape most scrapers can export:

    ts,source,tier,payload,status,bytes,attempt[,usd][,content_hash]

`usd` is computed from `--price tier=USD_PER_GB` when absent. `content_hash` (a hash of the
response body) unlocks the "unchanged downloads" finding.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

GB = 1024**3


@dataclass
class Finding:
    title: str
    impact_usd: float  # estimated spend this finding touches
    detail: str
    measure: str  # how to verify the fix


def read_log(path: str | Path, prices: dict[str, float] | None = None) -> list[dict]:
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            row = {
                "ts": float(r["ts"]),
                "source": r["source"],
                "tier": r["tier"],
                "payload": r.get("payload", ""),
                "status": int(r["status"]),
                "bytes": int(r["bytes"]),
                "attempt": int(r.get("attempt") or 0),
                "content_hash": r.get("content_hash", ""),
            }
            if r.get("usd"):
                row["usd"] = float(r["usd"])
            elif prices and row["tier"] in prices:
                row["usd"] = row["bytes"] / GB * prices[row["tier"]]
            else:
                raise ValueError(f"no usd column and no price for tier {row['tier']!r}")
            rows.append(row)
    return rows


def audit(rows: list[dict]) -> dict:
    total_usd = sum(r["usd"] for r in rows)
    by_source: dict[str, dict] = defaultdict(lambda: defaultdict(float))
    by_tier: dict[str, dict] = defaultdict(lambda: defaultdict(float))
    last_hash: dict[str, str] = {}
    unchanged_usd = 0.0
    unchanged_count = 0
    ok_200 = 0

    for r in sorted(rows, key=lambda r: r["ts"]):
        s, t = by_source[r["source"]], by_tier[r["tier"]]
        for agg in (s, t):
            agg["usd"] += r["usd"]
            agg["bytes"] += r["bytes"]
            agg["requests"] += 1
            agg["blocked"] += r["status"] == 403
            agg["retries"] += r["attempt"] > 0
            agg["ok"] += r["status"] != 403
        s["browser_full_usd"] += r["usd"] if r["payload"] == "browser_full" else 0
        if r["status"] == 403:
            s["blocked_usd"] += r["usd"]
        if r["status"] == 200:
            ok_200 += 1
            h = r["content_hash"]
            if h and last_hash.get(r["source"]) == h:
                unchanged_usd += r["usd"]
                unchanged_count += 1
                s["unchanged_usd"] += r["usd"]
            if h:
                last_hash[r["source"]] = h

    findings: list[Finding] = []
    ranked = sorted(by_source.items(), key=lambda kv: kv[1]["usd"], reverse=True)
    top_n = max(1, len(ranked) // 5)
    top_share = sum(v["usd"] for _, v in ranked[:top_n]) / total_usd if total_usd else 0

    findings.append(Finding(
        f"Top {top_n} of {len(ranked)} sources drive {top_share:.0%} of spend",
        sum(v["usd"] for _, v in ranked[:top_n]),
        "Optimise these first: " + ", ".join(k for k, _ in ranked[:top_n]),
        "cost per successful fetch for each of these sources, before vs after",
    ))

    browser_usd = sum(v["browser_full_usd"] for v in by_source.values())
    if browser_usd:
        findings.append(Finding(
            f"Full browser page loads account for {browser_usd / total_usd:.0%} of spend",
            browser_usd,
            "Block images/fonts/CSS in the browser, or use the site's own JSON/XHR endpoint where "
            "one exists, so paid proxy bandwidth carries data instead of assets.",
            "KB per fetch and USD per 1k successful fetches on the browser sources",
        ))

    if unchanged_count:
        findings.append(Finding(
            f"{unchanged_count / ok_200:.0%} of full downloads returned content identical to the "
            f"previous fetch",
            unchanged_usd,
            "Use conditional requests (If-None-Match / If-Modified-Since) where the source supports "
            "them, so unchanged pages come back as a headers-only 304, and slow the schedule on "
            "sources that rarely change.",
            "share of 304 responses, KB per fetch, and time to detect a change (must not get worse)",
        ))

    blocked_usd = sum(v["blocked_usd"] for v in by_source.values())
    retries = int(sum(v["retries"] for v in by_source.values()))
    if blocked_usd or retries:
        stormy = [k for k, v in ranked if v["requests"] and v["retries"] / v["requests"] > 0.2]
        findings.append(Finding(
            f"Blocked requests and retries: {retries} retries, ${blocked_usd:.4f} spent on block pages",
            blocked_usd,
            "Cap retries, back off between them, and escalate proxy tier per source only where the "
            "cheap tier is actually blocked. Retry-heavy sources: " + (", ".join(stormy) or "none"),
            "retries per successful fetch and block rate per tier",
        ))

    tier_rows = {
        k: {
            "usd": round(v["usd"], 2),
            "gb": round(v["bytes"] / GB, 3),
            "requests": int(v["requests"]),
            "block_rate": round(v["blocked"] / v["requests"], 3) if v["requests"] else 0,
        }
        for k, v in by_tier.items()
    }
    source_rows = [
        {
            "source": k,
            "usd": round(v["usd"], 2),
            "usd_per_1k_ok": round(v["usd"] / v["ok"] * 1000, 3) if v["ok"] else None,
            "block_rate": round(v["blocked"] / v["requests"], 3),
            "unchanged_usd": round(v["unchanged_usd"], 2),
        }
        for k, v in ranked
    ]
    findings.sort(key=lambda f: f.impact_usd, reverse=True)
    return {"total_usd": round(total_usd, 2), "tiers": tier_rows, "sources": source_rows,
            "findings": findings}


def render_markdown(result: dict) -> str:
    lines = ["# Scraper cost audit", "", f"Total spend in log: **${result['total_usd']:.2f}**", "",
             "## Findings, ranked by the spend they touch", ""]
    for i, f in enumerate(result["findings"], 1):
        lines += [f"### {i}. {f.title}", "", f"- Spend touched: ${f.impact_usd:.2f}" if f.impact_usd >= 0.01 else "- Spend touched: under $0.01",
                  f"- What to do: {f.detail}", f"- How to verify: {f.measure}", ""]
    lines += ["## Spend by proxy tier", "", "| Tier | USD | GB | Requests | Block rate |",
              "|---|---:|---:|---:|---:|"]
    for k, v in result["tiers"].items():
        lines.append(f"| {k} | {v['usd']:.2f} | {v['gb']} | {v['requests']} | {v['block_rate']:.1%} |")
    lines += ["", "## Top sources", "", "| Source | USD | USD per 1k OK fetches | Block rate | Unchanged-download USD |",
              "|---|---:|---:|---:|---:|"]
    for v in result["sources"][:10]:
        lines.append(f"| {v['source']} | {v['usd']:.2f} | {v['usd_per_1k_ok']} | {v['block_rate']:.1%} | "
                     f"{v['unchanged_usd']:.2f} |")
    return "\n".join(lines) + "\n"

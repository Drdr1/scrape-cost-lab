"""The numbers the client asked for, computed the same way for every strategy."""

from __future__ import annotations

from .sim import Result


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    s = sorted(values)
    k = (len(s) - 1) * p / 100
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def summarize(res: Result) -> dict:
    attempts = len(res.rows)
    ok = [r for r in res.rows if r.status != 403]
    usd = sum(r.usd for r in res.rows)
    total_bytes = sum(r.bytes for r in res.rows)
    retries = sum(1 for r in res.rows if r.attempt > 0)
    detected = len(res.detect_latencies)
    return {
        "strategy": res.strategy,
        "requests": attempts,
        "fetches": res.fetches,
        "successful_fetches": res.successful_fetches,
        "request_success_rate": round(len(ok) / attempts, 4) if attempts else 0.0,
        "retries_per_success": round(retries / res.successful_fetches, 3) if res.successful_fetches else 0.0,
        "not_modified_share": round(sum(1 for r in ok if r.status == 304) / len(ok), 4) if ok else 0.0,
        "total_gb": round(total_bytes / 1024**3, 3),
        "total_usd": round(usd, 2),
        "usd_per_1k_successful_fetches": round(usd / res.successful_fetches * 1000, 3)
        if res.successful_fetches else None,
        "kb_per_fetch": round(total_bytes / res.fetches / 1024, 1) if res.fetches else None,
        "detect_p50_min": _min(percentile(res.detect_latencies, 50)),
        "detect_p95_min": _min(percentile(res.detect_latencies, 95)),
        "changes_detected_share": round(detected / res.changes_total, 4) if res.changes_total else None,
        "limit_violations": len(res.violations),
        "skipped_disallowed": len(res.skipped_disallowed),
    }


def _min(seconds: float | None) -> float | None:
    return None if seconds is None else round(seconds / 60, 1)


def compare(base: dict, new: dict) -> dict:
    """Relative change for the headline metrics (negative = reduction)."""
    out = {}
    for k in ("total_usd", "total_gb", "usd_per_1k_successful_fetches", "kb_per_fetch",
              "detect_p50_min", "detect_p95_min", "requests"):
        a, b = base.get(k), new.get(k)
        out[k] = None if not a or b is None else round((b - a) / a * 100, 1)
    return out

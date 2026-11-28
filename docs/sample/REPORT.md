# Benchmark: 40 sources, mixed change rates, 24 hours

Synthetic sources and prices. The point is the method and the relative effect, not the absolute dollars.

- **Baseline (as found):** one 5-minute schedule for every source, residential proxies for everything, full browser loads, no conditional requests, up to 5 immediate retries.
- **Baseline, schedule made compliant:** the same setup, but no source is polled faster than it permits and disallowed sources are skipped. This is the fair comparison.
- **Optimized:** conditional requests, JSON endpoints, lean browser loads, datacenter first with per-source escalation, capped retries with backoff, adaptive schedules within each source's permitted rate.

Change is optimized vs the compliant baseline.

| Metric | Baseline (as found) | Baseline (compliant) | Optimized | Change |
|---|---:|---:|---:|---:|
| Cost (USD, 24h) | 36.24 | 25.56 | 1.6 | -93.7% |
| USD per 1k successful fetches | 3.146 | 3.096 | 0.093 | -97.0% |
| Bandwidth (GB) | 9.061 | 6.39 | 0.703 | -89.0% |
| KB per fetch | 824.8 | 811.6 | 42.5 | -94.8% |
| Requests | 11853 | 8507 | 18333 | +115.5% |
| Request success rate | 0.9719 | 0.9705 | 0.9455 |  |
| Retries per success | 0.029 | 0.03 | 0.057 |  |
| Time to detect change, p50 (min) | 2.5 | 2.7 | 0.7 | -74.1% |
| Time to detect change, p95 (min) | 4.8 | 6.2 | 6.4 | +3.2% |
| Changes detected | 0.9973 | 0.9973 | 0.9993 |  |
| Rate-limit / robots violations | 4594 | 0 | 0 |  |

## What each lever contributes

Optimized with one lever switched off. A big jump means that lever matters.

| Variant | USD | KB/fetch | Detect p50 (min) | Detect p95 (min) |
|---|---:|---:|---:|---:|
| optimized (all levers) | 1.6 | 42.5 | 0.7 | 6.4 |
| no conditional requests | 1.85 | 70.8 | 0.7 | 8.4 |
| no JSON endpoints | 16.63 | 274.5 | 0.7 | 6.4 |
| no lean browser | 4.41 | 159.8 | 0.7 | 6.4 |
| no proxy tiering | 2.81 | 42.5 | 0.7 | 6.4 |
| no adaptive schedule | 0.85 | 66.3 | 2.7 | 6.2 |

## Compliance

- Baseline violations: 4594 (e.g. catalogue-08: automated access disallowed but crawled; catalogue-16: automated access disallowed but crawled)
- Optimized violations: 0
- Sources skipped because automated access is disallowed: catalogue-08, catalogue-16

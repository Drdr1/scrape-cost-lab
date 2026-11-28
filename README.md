# scrape-cost-lab

A benchmark and audit kit for the two numbers that matter in a production scraper:
**what each successful fetch costs** and **how long it takes to notice that data changed**.

- `scrapebench audit` reads a scraper's request log and ranks where the money goes.
- `scrapebench bench` runs a typical setup and an optimized one against the same synthetic
  world of 40 sources, and measures cost per successful fetch, bytes per fetch, success rate,
  retries per success, and p50/p95 time to detect a change.
- Each source's permitted polling rate and robots rules are enforced, and a test proves the
  optimized crawler never breaks them.

> **Synthetic.** Sources, change rates, block rates and per-GB prices are invented to look like a
> mixed real workload. The point is the method and the *relative* effect of each lever, which is
> what a pilot on a real setup then confirms with real numbers.

```bash
python -m scrapebench bench scenarios/marketplace.json --out out   # writes REPORT.md, results.json, a request log
python -m scrapebench audit out/baseline_requests.csv               # audit any log in the same CSV shape
python -m pytest                                                    # 20 tests, about 3 seconds
```

## Results on the sample scenario

40 sources over 24 hours. "Compliant baseline" is the same naive setup with only its schedule
fixed to respect each source's permitted rate. That's the fair comparison. Full report:
[`docs/sample/REPORT.md`](docs/sample/REPORT.md).

| Metric | Baseline (as found) | Baseline (compliant) | Optimized | Change vs compliant |
|---|---:|---:|---:|---:|
| USD per 1k successful fetches | 3.146 | 3.096 | 0.093 | **−97%** |
| KB per fetch | 824.8 | 811.6 | 42.5 | **−95%** |
| Total cost, 24 h | $36.24 | $25.56 | $1.60 | **−94%** |
| Time to detect a change, p50 | 2.5 min | 2.7 min | 0.7 min | **−74%** |
| Time to detect a change, p95 | 4.8 min | 6.2 min | 6.4 min | about the same |
| Rate-limit / robots violations | 4,594 | 0 | 0 | |

The as-found baseline only looks fast because it polls sources faster than they permit and
crawls two sources that disallow automated access. An audit should flag that before anything
else.

## The levers, and what each one is worth

Each lever is switched off in turn (from [`docs/sample/REPORT.md`](docs/sample/REPORT.md)):

| Variant | USD, 24 h | KB/fetch | Detect p50 | What it shows |
|---|---:|---:|---:|---|
| all levers | 1.60 | 42.5 | 0.7 min | |
| no JSON endpoints | 16.63 | 274.5 | 0.7 min | the biggest saving: fetch the data, not the page |
| no lean browser | 4.41 | 159.8 | 0.7 min | images, fonts and CSS are most browser bytes |
| no proxy tiering | 2.81 | 42.5 | 0.7 min | residential only where datacenter is actually blocked |
| no conditional requests | 1.85 | 70.8 | 0.7 min | unchanged pages should cost a 304, not a page |
| no adaptive schedule | 0.85 | 66.3 | 2.7 min | adaptive polling *spends* some of the savings on speed |

The last row is the trade-off to discuss with the owner of the data. Adaptive scheduling isn't a
cost lever here: it polls fast-changing sources up to their permitted rate. That is how the
optimized crawler detects changes 4x faster while still costing 94% less.

## How the optimized crawler works

| Lever | What it does |
|---|---|
| Conditional requests | Stores `ETag` / `Last-Modified` and sends `If-None-Match` / `If-Modified-Since`. An unchanged page is a ~450-byte 304. A real HTTP test proves it ([`http_fetch.py`](scrapebench/http_fetch.py)). |
| JSON endpoints | Uses the site's own data endpoint when it has one, instead of rendering the page. |
| Lean browser | When a browser is unavoidable, blocks images, fonts and CSS, and keeps the document plus the scripts and XHR it needs. |
| Proxy tiering | Datacenter first. Escalates to residential within a fetch when blocked, and per source once its datacenter block rate passes 30%. |
| Capped retries | At most 2 retries, with exponential backoff and a tier escalation, instead of hammering the same pool. |
| Adaptive schedule | Estimates each source's change rate from the share of polls that found a change (Cho & Garcia-Molina's estimator, unbiased when several changes land between polls). It polls several times per expected change, more often when a poll is cheap (304 or JSON), and never faster than the source permits or slower than a 15-minute freshness cap. |
| Compliance | Each source declares its permitted minimum interval and whether automated access is allowed. The crawler skips disallowed sources and never schedules below the floor. Tests check every gap. |

## Auditing a real setup

Export one row per HTTP request:

```
ts,source,tier,payload,status,bytes,attempt[,usd][,content_hash]
```

```bash
python -m scrapebench audit requests.csv --price residential=4.0 --price datacenter=0.6
```

Findings are ranked by the spend they touch, and each says what to do and how to verify it.
They cover full browser loads, downloads identical to the previous fetch (needs `content_hash`),
concentration in a few sources, and retries and block pages by tier. Sample:
[`docs/sample/AUDIT.md`](docs/sample/AUDIT.md).

## Layout

```
scrapebench/
  model.py        sources, proxy tiers, scenario loader
  strategies.py   Baseline and Optimized (each lever switchable)
  sim.py          discrete-time crawl simulation, same world for every strategy
  metrics.py      cost/fetch, KB/fetch, success, retries, p50/p95 time to detect
  audit.py        request-log audit and ranked findings
  http_fetch.py   real conditional HTTP fetcher (stdlib)
  cli.py          bench / audit
scenarios/        marketplace.json (40 sources)
docs/sample/      generated REPORT.md, AUDIT.md, results.json
tests/            20 tests: compliance, headline metrics, each lever, estimator, audit, real HTTP 304
```

## Not covered here

- No real target sites and no real proxy provider. A pilot measures those on the actual setup.
- No anti-bot evasion. The approach is to fetch less and fetch smarter within each source's terms.

## License

MIT

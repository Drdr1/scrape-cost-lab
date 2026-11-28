# Scraper cost audit

Total spend in log: **$36.24**

## Findings, ranked by the spend they touch

### 1. Full browser page loads account for 91% of spend

- Spend touched: $32.81
- What to do: Block images/fonts/CSS in the browser, or use the site's own JSON/XHR endpoint where one exists, so paid proxy bandwidth carries data instead of assets.
- How to verify: KB per fetch and USD per 1k successful fetches on the browser sources

### 2. 89% of full downloads returned content identical to the previous fetch

- Spend touched: $29.45
- What to do: Use conditional requests (If-None-Match / If-Modified-Since) where the source supports them, so unchanged pages come back as a headers-only 304, and slow the schedule on sources that rarely change.
- How to verify: share of 304 responses, KB per fetch, and time to detect a change (must not get worse)

### 3. Top 8 of 40 sources drive 54% of spend

- Spend touched: $19.42
- What to do: Optimise these first: spa-pricing-06, spa-pricing-02, spa-pricing-07, spa-pricing-03, spa-pricing-08, spa-pricing-04, spa-pricing-05, spa-pricing-01
- How to verify: cost per successful fetch for each of these sources, before vs after

### 4. Blocked requests and retries: 333 retries, $0.0032 spent on block pages

- Spend touched: under $0.01
- What to do: Cap retries, back off between them, and escalate proxy tier per source only where the cheap tier is actually blocked. Retry-heavy sources: none
- How to verify: retries per successful fetch and block rate per tier

## Spend by proxy tier

| Tier | USD | GB | Requests | Block rate |
|---|---:|---:|---:|---:|
| residential | 36.24 | 9.061 | 11853 | 2.8% |

## Top sources

| Source | USD | USD per 1k OK fetches | Block rate | Unchanged-download USD |
|---|---:|---:|---:|---:|
| spa-pricing-06 | 2.63 | 9.131 | 4.6% | 2.45 |
| spa-pricing-02 | 2.61 | 9.045 | 4.0% | 2.45 |
| spa-pricing-07 | 2.51 | 8.704 | 2.0% | 2.32 |
| spa-pricing-03 | 2.48 | 8.619 | 4.6% | 2.21 |
| spa-pricing-08 | 2.38 | 8.278 | 4.0% | 2.23 |
| spa-pricing-04 | 2.36 | 8.192 | 4.6% | 2.19 |
| spa-pricing-05 | 2.24 | 7.766 | 2.4% | 2.05 |
| spa-pricing-01 | 2.21 | 7.68 | 4.3% | 2.06 |
| fast-listings-06 | 1.81 | 6.301 | 8.3% | 1.05 |
| fast-listings-02 | 1.80 | 6.242 | 4.3% | 1.09 |

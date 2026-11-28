"""Sources, proxy tiers and scenario loading.

Everything is synthetic: sources stand in for real sites with different change
rates, page weights, blocking behaviour and access rules.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

GB = 1024**3


@dataclass(frozen=True)
class ProxyTier:
    name: str
    usd_per_gb: float
    latency_s: float


@dataclass(frozen=True)
class Source:
    id: str
    mean_change_interval_s: float  # how often the data really changes
    html_bytes: int  # main document size
    asset_bytes: int  # images/css/fonts/scripts a full browser load pulls
    json_bytes: int | None  # size of the site's own data endpoint, if one exists
    needs_browser: bool  # page only renders with JS
    supports_conditional: bool  # honours If-None-Match / If-Modified-Since
    block_rate: dict[str, float]  # per proxy tier, probability a request is blocked
    permitted_min_interval_s: float  # fastest cadence the source's terms/limits allow
    robots_allowed: bool = True


@dataclass
class Scenario:
    name: str
    duration_s: float
    tiers: dict[str, ProxyTier]
    sources: list[Source]
    seed: int = 7
    headers_bytes: int = 600  # request + response headers per exchange
    not_modified_bytes: int = 450  # a 304 carries headers only
    meta: dict = field(default_factory=dict)


def load_scenario(path: str | Path) -> Scenario:
    raw = json.loads(Path(path).read_text())
    tiers = {t["name"]: ProxyTier(**t) for t in raw["tiers"]}
    sources = [Source(**s) for s in _expand(raw["source_groups"])]
    return Scenario(
        name=raw["name"],
        duration_s=raw["duration_hours"] * 3600,
        tiers=tiers,
        sources=sources,
        seed=raw.get("seed", 7),
        meta=raw.get("meta", {}),
    )


def _expand(groups: list[dict]) -> list[dict]:
    """A group describes N similar sources; vary sizes slightly so they aren't clones."""
    out = []
    for g in groups:
        count = g.pop("count")
        prefix = g.pop("prefix")
        for i in range(count):
            s = dict(g)
            s["id"] = f"{prefix}-{i + 1:02d}"
            wobble = 1 + ((i * 37) % 21 - 10) / 100  # deterministic +-10%
            s["html_bytes"] = int(g["html_bytes"] * wobble)
            s["asset_bytes"] = int(g["asset_bytes"] * wobble)
            if g.get("json_bytes"):
                s["json_bytes"] = int(g["json_bytes"] * wobble)
            # every 5th source in a group disallows automated access: it must be skipped
            if g.get("robots_disallow_every") and (i + 1) % g["robots_disallow_every"] == 0:
                s["robots_allowed"] = False
            s.pop("robots_disallow_every", None)
            out.append(s)
    return out

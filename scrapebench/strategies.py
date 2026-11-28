"""Crawl strategies.

`Baseline` is the setup most teams end up with: one schedule for every source, residential
proxies for everything, full browser loads, no conditional requests, and immediate retries.

`Optimized` applies the levers an audit usually finds, one per class, so each can be switched
off to measure its individual effect.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from .model import Source


@dataclass
class Plan:
    """What one fetch attempt will do."""

    tier: str
    payload: str  # "browser_full" | "browser_lean" | "html" | "json"
    conditional: bool


@dataclass
class Baseline:
    name: str = "baseline"
    interval_s: float = 300.0
    tier: str = "residential"
    max_retries: int = 5
    retry_backoff_s: float = 0.0
    # True models the same naive setup after only its schedule was made compliant, so
    # detection speed can be compared fairly against a strategy that respects limits.
    compliant: bool = False

    def plan(self, src: Source, attempt: int, state: dict) -> Plan:
        payload = "browser_full" if src.needs_browser else "html"
        return Plan(self.tier, payload, conditional=False)

    def next_interval(self, src: Source, state: dict) -> float:
        if self.compliant:
            return max(self.interval_s, src.permitted_min_interval_s)
        return self.interval_s

    def on_result(self, src: Source, state: dict, tier: str, blocked: bool) -> None:
        pass

    def retry_delay(self, attempt: int) -> float:
        return self.retry_backoff_s

    def respects_limits(self) -> bool:
        return self.compliant


@dataclass
class Optimized:
    name: str = "optimized"
    conditional: bool = True
    use_json: bool = True
    lean_browser: bool = True
    tiering: bool = True
    adaptive: bool = True
    max_retries: int = 2
    # adaptive schedule bounds
    min_interval_s: float = 60.0
    max_interval_s: float = 900.0  # freshness cap: no source waits longer than 15 min
    initial_interval_s: float = 300.0
    # Poll several times per expected change so detection stays fast. Sources that answer
    # conditional requests are polled much more often: an unchanged poll is a ~450-byte 304.
    polls_per_change: float = 12.0
    polls_per_change_conditional: float = 96.0
    block_escalate_threshold: float = 0.3
    tiers_cheap_first: tuple[str, ...] = ("datacenter", "residential")
    options: dict = field(default_factory=dict)

    # --- payload and proxy choice -----------------------------------------------------
    def plan(self, src: Source, attempt: int, state: dict) -> Plan:
        if self.use_json and src.json_bytes:
            payload = "json"
        elif src.needs_browser:
            payload = "browser_lean" if self.lean_browser else "browser_full"
        else:
            payload = "html"
        tier = self._tier_for(src, attempt, state)
        return Plan(tier, payload, conditional=self.conditional and src.supports_conditional)

    def _tier_for(self, src: Source, attempt: int, state: dict) -> str:
        if not self.tiering:
            return "residential"
        # Learned per source: escalate once the cheap tier's observed block rate is high.
        stats = state.setdefault("tier_stats", {})
        cheap, expensive = self.tiers_cheap_first
        tried, blocked = stats.get(cheap, (0, 0))
        if tried >= 5 and blocked / tried >= self.block_escalate_threshold:
            return expensive
        # within one fetch, a block on the cheap tier escalates the retry
        return cheap if attempt == 0 else expensive

    def on_result(self, src: Source, state: dict, tier: str, blocked: bool) -> None:
        stats = state.setdefault("tier_stats", {})
        tried, b = stats.get(tier, (0, 0))
        stats[tier] = (tried + 1, b + int(blocked))

    def retry_delay(self, attempt: int) -> float:
        return 2.0 * 2**attempt

    # --- schedule ---------------------------------------------------------------------
    def next_interval(self, src: Source, state: dict) -> float:
        floor = max(self.min_interval_s, src.permitted_min_interval_s)
        if not self.adaptive:
            return max(self.initial_interval_s, floor)
        rate = self.estimated_change_rate(state)
        if rate is None:
            return max(self.initial_interval_s, floor)
        cheap_poll = (self.conditional and src.supports_conditional) or (self.use_json and src.json_bytes)
        per_change = self.polls_per_change_conditional if cheap_poll else self.polls_per_change
        target = 1 / (rate * per_change)
        # Stretch gradually (at most 1.5x per poll) so one quiet spell can't jump to the cap.
        prev = state.get("interval_s", max(self.initial_interval_s, floor))
        # The permitted floor always wins, even over the freshness cap.
        interval = max(min(target, prev * 1.5, self.max_interval_s), floor)
        state["interval_s"] = interval
        return interval

    @staticmethod
    def estimated_change_rate(state: dict) -> float | None:
        """Changes per second, from the share of polls that saw a change.

        Cho & Garcia-Molina's estimator for a Poisson source polled at intervals: with n polls
        and x of them seeing a change, rate = -ln((n - x + 0.5) / (n + 0.5)) / mean_interval.
        Unlike averaging the gaps between detected changes, it isn't biased when several
        changes land between two polls.
        """
        n, x, total = state.get("polls", 0), state.get("changed_polls", 0), state.get("polled_s", 0.0)
        if n < 3 or total <= 0:
            return None
        rate = -math.log((n - x + 0.5) / (n + 0.5)) / (total / n)
        # With few or no changes observed yet, don't conclude the source is static: assume at
        # least one change could happen within the time watched so far.
        return max(rate, 1 / total)

    def observe_poll(self, state: dict, interval_s: float, changed: bool) -> None:
        state["polls"] = state.get("polls", 0) + 1
        state["changed_polls"] = state.get("changed_polls", 0) + int(changed)
        state["polled_s"] = state.get("polled_s", 0.0) + interval_s

    def respects_limits(self) -> bool:
        return True

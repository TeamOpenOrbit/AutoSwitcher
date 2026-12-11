"""Pure domain: usage windows, switching policy, and the switch decision.

No I/O here. The CLI, hooks and supervisor parse raw data into these types
at their boundaries and call `decide`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Mapping, Optional, Union

WINDOWS = ("five_hour", "seven_day")


@dataclass(frozen=True)
class Window:
    used_percentage: float
    resets_at: int  # epoch seconds, as Claude Code's statusline reports it

    def used_at(self, now: float) -> float:
        # A window that has reset is empty until the account is used again.
        return 0.0 if now >= self.resets_at else self.used_percentage


@dataclass(frozen=True)
class Usage:
    observed_at: int
    source: str  # "statusline" (official) or "oauth_api" (unofficial adapter)
    five_hour: Optional[Window] = None
    seven_day: Optional[Window] = None

    def used_at(self, now: float) -> dict[str, float]:
        out = {}
        for name in WINDOWS:
            w = getattr(self, name)
            out[name] = w.used_at(now) if w else 0.0
        return out

    def to_json(self) -> dict:
        d: dict = {"observed_at": self.observed_at, "source": self.source}
        for name in WINDOWS:
            w = getattr(self, name)
            if w:
                d[name] = {"used_percentage": w.used_percentage, "resets_at": w.resets_at}
        return d

    @staticmethod
    def from_json(d: Mapping) -> "Usage":
        return Usage(
            observed_at=int(d["observed_at"]),
            source=str(d.get("source", "statusline")),
            **{n: _window(d.get(n)) for n in WINDOWS},
        )


def _window(raw) -> Optional[Window]:
    if not isinstance(raw, Mapping):
        return None
    try:
        return Window(float(raw["used_percentage"]), int(raw["resets_at"]))
    except (KeyError, TypeError, ValueError):
        return None


def parse_rate_limits(statusline: Mapping, now: int) -> Optional[Usage]:
    """Parse the `rate_limits` object Claude Code sends to a statusline command.

    Absent for API-key users and before the session's first API response.
    """
    rl = statusline.get("rate_limits")
    if not isinstance(rl, Mapping):
        return None
    windows = {n: _window(rl.get(n)) for n in WINDOWS}
    if not any(windows.values()):
        return None
    return Usage(observed_at=now, source="statusline", **windows)


@dataclass(frozen=True)
class Policy:
    five_hour: float = 90.0
    seven_day: float = 95.0
    cooldown_seconds: int = 1800

    def limit(self, window: str) -> float:
        return getattr(self, window)

    def over(self, usage: Optional[Usage], now: float) -> bool:
        if usage is None:
            return False
        used = usage.used_at(now)
        return any(used[w] >= self.limit(w) for w in WINDOWS)

    def headroom(self, usage: Optional[Usage], now: float) -> float:
        """Smallest distance to a line, in percentage points. Unknown usage counts as empty."""
        used = usage.used_at(now) if usage else {w: 0.0 for w in WINDOWS}
        return min(self.limit(w) - used[w] for w in WINDOWS)


@dataclass(frozen=True)
class Stay:
    reason: str


@dataclass(frozen=True)
class SwitchTo:
    account: str
    reason: str


Decision = Union[Stay, SwitchTo]


def decide(
    current: str,
    accounts: list[str],
    usage: Mapping[str, Optional[Usage]],
    policy: Policy,
    now: float,
    unavailable: frozenset[str] = frozenset(),
    forced_reason: Optional[str] = None,
) -> Decision:
    """Pick the account to move to, or stay.

    `forced_reason` means the current account must be left regardless of its
    numbers (it hit a hard limit or an auth error).
    """
    cur = usage.get(current)
    if forced_reason is None and not policy.over(cur, now):
        return Stay("under thresholds")
    reason = forced_reason or _over_reason(current, cur, policy, now)
    candidates = [
        a
        for a in accounts
        if a != current and a not in unavailable and not policy.over(usage.get(a), now)
    ]
    if not candidates:
        return Stay(f"{reason}; no other account has room")
    best = max(candidates, key=lambda a: policy.headroom(usage.get(a), now))
    return SwitchTo(best, reason)


def pick_initial(
    accounts: list[str],
    usage: Mapping[str, Optional[Usage]],
    policy: Policy,
    now: float,
    unavailable: frozenset[str] = frozenset(),
) -> Optional[str]:
    """Account with the most headroom; falls back to an over-threshold one rather than none."""
    usable = [a for a in accounts if a not in unavailable]
    if not usable:
        return None
    return max(usable, key=lambda a: policy.headroom(usage.get(a), now))


def _over_reason(name: str, usage: Optional[Usage], policy: Policy, now: float) -> str:
    used = usage.used_at(now) if usage else {}
    parts = [f"{w} {used[w]:.0f}% >= {policy.limit(w):.0f}%" for w in WINDOWS if used.get(w, 0) >= policy.limit(w)]
    return f"{name}: " + ", ".join(parts)

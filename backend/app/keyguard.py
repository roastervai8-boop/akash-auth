"""License-key brute-force guard (v2.6.0).

The compact key format carries 32 bits ("ea8dab6a" = 8 hex chars). That is
comfortable to read, copy and paste from a screenshot, but it is also small
enough that an attacker could walk the key space if /api/sdk/licenses/* could
be probed without limits.

This module turns that walk into a crawl. Two independent budgets:

  * per-app budget  - repeated failures against one APP_ID back off hard.
  * global budget   - rotating the APP_ID does not reset the wall, because
                      every failure across every app shares one budget.

Both budgets are time-decayed (15 minute window), so an abandoned attack
heals on its own. A successful license check clears the per-app budget, so a
legitimate user who fat-fingers a key once is never punished.

State is process-local and intentionally ephemeral: a redeploy resets the
windows, which is acceptable because the per-IP rate limiter still applies
and the global window rebuilds within seconds of a sustained attack.
"""

import time
from threading import Lock

# Failures older than this stop counting.
_WINDOW_SEC = 900.0
# Per-app tiers: (failure count, seconds the next attempt must wait).
_APP_TIERS: tuple[tuple[int, float], ...] = (
    (5, 15.0),  # 5 failures ->15 second wait
    (10, 60.0),  #10 failures ->1 minute wait
    (20, 300.0),  #20 failures ->5 minute wait
    (40, 900.0),  #40 failures ->15 minute wait
)
# Global tiers: same idea, but one budget for every app. These thresholds are
# high enough that normal typing mistakes never reach them.
_GLOBAL_TIERS: tuple[tuple[int, float], ...] = (
    (50, 5.0),  # 50 failures ->5 second wait
    (150, 30.0),  #150 failures ->30 second wait
    (400, 120.0),  #400 failures ->2 minute wait
    (1000, 300.0),  #1000 failures ->5 minute wait
)
# Memory ceiling for the per-app map.
_APP_HARD_CAP = 5_000

_guard = Lock()
_app_failures: dict[str, list[float]] = {}
_global_failures: list[float] = []


def _tier_delay(count: int, tiers: tuple[tuple[int, float], ...]) -> float:
    """Delay for a failure count: the highest tier whose threshold is met."""
    delay = 0.0
    for threshold, seconds in tiers:
        if count >= threshold:
            delay = seconds
    return delay


def _prune(timestamps: list[float], now: float) -> list[float]:
    cutoff = now - _WINDOW_SEC
    if timestamps and timestamps[0] < cutoff:
        timestamps = [ts for ts in timestamps if ts >= cutoff]
    return timestamps


def cooldown_seconds(app_id: str) -> float:
    """Seconds the next license probe for this app must wait (0 = go)."""
    now = time.monotonic()
    with _guard:
        app_stamps = _prune(_app_failures.get(app_id, []), now)
        if app_stamps:
            _app_failures[app_id] = app_stamps
        global_stamps = _prune(_global_failures, now)
        _global_failures[:] = global_stamps

        app_delay = 0.0
        if app_stamps:
            app_delay = max(
                0.0, _tier_delay(len(app_stamps), _APP_TIERS) - (now - app_stamps[-1])
            )
        global_delay = 0.0
        if global_stamps:
            global_delay = max(
                0.0, _tier_delay(len(global_stamps), _GLOBAL_TIERS) - (now - global_stamps[-1])
            )
    return max(app_delay, global_delay)


def record_failure(app_id: str) -> None:
    """Count a rejected key (unknown key, or key owned by another app)."""
    now = time.monotonic()
    key = (app_id or "").strip()
    with _guard:
        stamps = _app_failures.setdefault(key, [])
        stamps.append(now)
        _app_failures[key] = _prune(stamps, now)
        if len(_app_failures) > _APP_HARD_CAP:
            oldest = min(_app_failures, key=lambda item: _app_failures[item][-1])
            _app_failures.pop(oldest, None)
        _global_failures.append(now)
        _global_failures[:] = _prune(_global_failures, now)


def record_success(app_id: str) -> None:
    """A valid key clears that app's budget. The global budget keeps its
    history, so rotating app ids cannot launder an ongoing attack."""
    key = (app_id or "").strip()
    with _guard:
        _app_failures.pop(key, None)


def reset() -> None:
    """Clear every budget (tests and manual recovery)."""
    with _guard:
        _app_failures.clear()
        _global_failures.clear()

"""In-memory anti-tamper guards for AKASH AUTH.

Three protections that require no database schema:

1. Nonce replay cache - a client_nonce is single-use per scope, so a captured
   login or heartbeat request cannot be replayed to mint sessions or fake scans.
2. Login lockout      - progressive lockout after repeated failed admin logins
   (5 fails -> 60s, 8 -> 5min, 12 -> 30min within a 15-minute window, keyed
   by email + client IP so a distributed attacker cannot lock out one victim
   from a single source, and one noisy IP cannot lock every account).
3. Token revocation   - logout records the JWT jti so the access token dies
   immediately instead of surviving its full 60-minute expiry.

State is process-local and intentionally ephemeral: guards reset on redeploy,
which is acceptable because every nonce window, lockout window, and token
lifetime is short. All entry points are thread-safe under a single lock.
"""

import math
import time
from threading import Lock

_NONCE_TTL_SEC = 900.0  # consumed nonces live for15 minutes
_LOCKOUT_WINDOW_SEC = 900.0  # failures older than15 minutes stop counting
_LOCKOUT_TIERS: tuple[tuple[int, float], ...] = (
    (5, 60.0),  # 5 failures  ->60 second lock
    (8, 300.0),  # 8 failures  ->5 minute lock
    (12, 1800.0),  #12 failures ->30 minute lock
)
# Per-IP ceiling across every account: catches password spraying where the
# attacker rotates emails from one host.
_IP_LOCKOUT_TIERS: tuple[tuple[int, float], ...] = (
    (20, 900.0),  #20 failures ->15 minute lock
    (40, 3600.0),  #40 failures ->1 hour lock
)
_NONCE_HARD_CAP = 10_000  # memory ceiling; oldest swept first on overflow

_guard = Lock()
_nonces: dict[str, float] = {}  # "scope\x00nonce" -> monotonic expiry
_failures: dict[str, list[float]] = {}  # "email\x00ip" -> failure timestamps
_lock_until: dict[str, float] = {}  # "email\x00ip" -> monotonic lock expiry
_ip_failures: dict[str, list[float]] = {}  # "ip" -> failure timestamps
_ip_lock_until: dict[str, float] = {}  # "ip" -> monotonic lock expiry
_revoked: dict[str, float] = {}  # jti -> epoch expiry
_run_last: dict[str, float] = {}  # activity throttle key -> monotonic expiry


def _nonce_key(scope: str, nonce: str) -> str:
    return f"{scope}\x00{nonce}"


def _lockout_key(email: str, ip: str) -> str:
    return f"{email.strip().lower()}\x00{ip}"


def nonce_seen(scope: str, nonce: str) -> bool:
    """True when this scoped nonce was already consumed by a successful call."""
    key = _nonce_key(scope, nonce)
    with _guard:
        expiry = _nonces.get(key)
        if expiry is None:
            return False
        if expiry <= time.monotonic():
            del _nonces[key]
            return False
        return True


def consume_nonce(scope: str, nonce: str) -> None:
    """Mark a scoped nonce as used. Call only on success paths so retried
    failures with the same nonce are not falsely flagged as replays."""
    now = time.monotonic()
    key = _nonce_key(scope, nonce)
    with _guard:
        if len(_nonces) >= _NONCE_HARD_CAP:
            expired = [k for k, exp in _nonces.items() if exp <= now]
            for k in expired:
                del _nonces[k]
            if len(_nonces) >= _NONCE_HARD_CAP:
                # Still full of live entries: drop everything rather than grow.
                _nonces.clear()
        _nonces[key] = now + _NONCE_TTL_SEC


def record_login_failure(email: str, ip: str) -> None:
    """Record one failed admin login and escalate the lockout tier if the
    failure count has crossed a threshold. The per-IP bucket escalates too, so
    spraying one host against many emails still gets locked."""
    key = _lockout_key(email, ip)
    now = time.monotonic()
    with _guard:
        window = _failures.setdefault(key, [])
        cutoff = now - _LOCKOUT_WINDOW_SEC
        window[:] = [t for t in window if t > cutoff]
        window.append(now)
        for threshold, duration in _LOCKOUT_TIERS:
            if len(window) >= threshold:
                current = _lock_until.get(key, 0.0)
                _lock_until[key] = max(current, now + duration)

        ip_window = _ip_failures.setdefault(ip, [])
        ip_window[:] = [t for t in ip_window if t > cutoff]
        ip_window.append(now)
        for threshold, duration in _IP_LOCKOUT_TIERS:
            if len(ip_window) >= threshold:
                current = _ip_lock_until.get(ip, 0.0)
                _ip_lock_until[ip] = max(current, now + duration)


def lockout_remaining(email: str, ip: str) -> int:
    """Seconds until this email + IP may attempt a login again; 0 = allowed.
    The per-IP lock wins when it is stricter."""
    key = _lockout_key(email, ip)
    now = time.monotonic()
    with _guard:
        until = _lock_until.get(key, 0.0)
        ip_until = _ip_lock_until.get(ip, 0.0)
        remaining = 0
        if until > now:
            remaining = int(math.ceil(until - now))
        if ip_until > now:
            remaining = max(remaining, int(math.ceil(ip_until - now)))
        if remaining == 0:
            if key in _lock_until:
                del _lock_until[key]
            window = _failures.get(key)
            if window is not None:
                window[:] = [t for t in window if t > now - _LOCKOUT_WINDOW_SEC]
                if not window:
                    del _failures[key]
            if ip in _ip_lock_until:
                del _ip_lock_until[ip]
            ip_window = _ip_failures.get(ip)
            if ip_window is not None:
                ip_window[:] = [t for t in ip_window if t > now - _LOCKOUT_WINDOW_SEC]
                if not ip_window:
                    del _ip_failures[ip]
        return remaining


def clear_login_failures(email: str, ip: str) -> None:
    """Wipe the failure window and lock on a successful login."""
    key = _lockout_key(email, ip)
    with _guard:
        _failures.pop(key, None)
        _lock_until.pop(key, None)


def revoke_token(jti: str, expires_at_epoch: float) -> None:
    """Kill a JWT by its jti until its natural exp passes."""
    now = time.time()
    with _guard:
        expired = [k for k, exp in _revoked.items() if exp <= now]
        for k in expired:
            del _revoked[k]
        if expires_at_epoch > now:
            _revoked[jti] = expires_at_epoch


def should_log_run(key: str, interval_sec: float = 60.0) -> bool:
    """Rate-gate activity rows so check-ins and scans cannot flood the feed.

    Returns True at most once per key per interval. Startup license checks use
    a60s window per app+device; first-heartbeat-per-session uses a long window
    so one app launch produces one run row.
    """
    now = time.monotonic()
    with _guard:
        expiry = _run_last.get(key)
        if expiry is not None and expiry > now:
            return False
        if len(_run_last) >=5000:
            stale = [k for k, exp in _run_last.items() if exp <= now]
            for k in stale:
                del _run_last[k]
            if len(_run_last) >=5000:
                _run_last.clear()
        _run_last[key] = now + interval_sec
        return True


def is_token_revoked(jti: str) -> bool:
    """True when this jti was explicitly revoked and has not yet expired."""
    with _guard:
        expiry = _revoked.get(jti)
        if expiry is None:
            return False
        if expiry <= time.time():
            del _revoked[jti]
            return False
        return True


def reset_antitamper() -> None:
    """Clear all guard state. Tests call this between cases."""
    with _guard:
        _nonces.clear()
        _failures.clear()
        _lock_until.clear()
        _ip_failures.clear()
        _ip_lock_until.clear()
        _revoked.clear()
        _run_last.clear()

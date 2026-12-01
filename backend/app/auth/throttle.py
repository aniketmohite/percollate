"""Failed sign-in throttling (in memory; the application is a single process per data directory, D24/D76-era lock).

After FREE_ATTEMPTS consecutive failures for an account, further attempts for that account are refused with 429 for
a growing interval (30 s, doubling, capped at MAX_LOCK_S) whether or not the password is right, so online guessing is slowed to a
few attempts per window. A successful sign-in clears the account's counter. Unknown accounts are throttled exactly like real ones
(no enumeration signal). Trade-off: someone who knows an address can delay that user's sign-in by at most MAX_LOCK_S at a time.
Throttling is per account, not per client address: behind the local development proxy every browser has the same address, so an
address-based lock would lock everyone out.

Lockout abuse: a browser that has signed in to the account before carries a signed device cookie; its attempts are counted in
its own bucket ('dev:<id>'), so failures by anyone else - however sustained - never lock that browser out. Attempts made while
a bucket is locked are refused without being counted, so a lock never extends itself; it expires after at most MAX_LOCK_S.
"""
import threading, time

FREE_ATTEMPTS = 5
BASE_LOCK_S = 30
MAX_LOCK_S = 300
WINDOW_S = 900

_state: dict[str, dict] = {}
_lock = threading.Lock()


def _keys(email: str, device: str | None = None) -> list[str]:
    return [f'dev:{device}'] if device else [f'acct:{email}']


def retry_after(email: str, client: str | None = None, now: float | None = None) -> int:
    now = time.time() if now is None else now
    with _lock:
        wait = 0
        for k in _keys(email, client):
            s = _state.get(k)
            if s and s['until'] > now: wait = max(wait, int(s['until'] - now) + 1)
        return wait


def failed(email: str, client: str | None = None, now: float | None = None) -> None:
    now = time.time() if now is None else now
    with _lock:
        for k in _keys(email, client):
            s = _state.get(k)
            if not s or now - s['last'] > WINDOW_S: s = {'n': 0, 'until': 0.0, 'last': now}
            s['n'] += 1; s['last'] = now
            if s['n'] >= FREE_ATTEMPTS:
                s['until'] = now + min(MAX_LOCK_S, BASE_LOCK_S * 2 ** (s['n'] - FREE_ATTEMPTS))
            _state[k] = s
        if len(_state) > 50_000:                                            # bounded memory
            for k in [k for k, v in _state.items() if now - v['last'] > WINDOW_S]: _state.pop(k, None)


def succeeded(email: str, device: str | None = None) -> None:
    with _lock:
        for k in _keys(email, device): _state.pop(k, None)


def reset() -> None:
    with _lock: _state.clear()

"""Password hashing (stdlib scrypt) and signed, expiring session tokens (stdlib HMAC-SHA256).

Token = base64url(json{uid, sv, iat, exp}) + '.' + base64url(hmac_sha256(secret, payload)).
`sv` is users.session_version: logout bumps it, invalidating every outstanding token for that user.
"""
import base64, hashlib, hmac, json, os, secrets, stat, time
from pathlib import Path

from app.core.config import get_settings

SCRYPT_N, SCRYPT_R, SCRYPT_P, SALT_BYTES, DKLEN = 2 ** 14, 8, 1, 16, 32


import threading
_HASHING = threading.BoundedSemaphore(2)      # scrypt is ~50 ms of CPU and 16 MB: a sign-in storm cannot occupy the whole server


def hash_password(password: str) -> str:
    salt = os.urandom(SALT_BYTES)
    with _HASHING:
        dk = hashlib.scrypt(password.encode('utf-8'), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=DKLEN)
    return f'scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${salt.hex()}${dk.hex()}'


def verify_password(password: str, stored: str) -> bool:
    try:
        algo, n, r, p, salt, dk = stored.split('$')
        if algo != 'scrypt': return False
        with _HASHING:
            cand = hashlib.scrypt(password.encode('utf-8'), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=len(dk) // 2)
        return hmac.compare_digest(cand.hex(), dk)
    except (ValueError, TypeError):
        return False


_DUMMY_HASH = None


def dummy_verify() -> None:
    """Spend comparable time when the user does not exist (reduces account-enumeration timing signal)."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None: _DUMMY_HASH = hash_password(secrets.token_hex(8))
    verify_password('x', _DUMMY_HASH)


def _secret() -> bytes:
    s = get_settings()
    if s.secret_key:
        return s.secret_key.encode()
    p: Path = s.data_dir / 'secret.key'
    if not p.exists():
        s.data_dir.mkdir(parents=True, exist_ok=True)
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, stat.S_IRUSR | stat.S_IWUSR)
        with os.fdopen(fd, 'w') as f: f.write(secrets.token_hex(32))
    return p.read_text().strip().encode()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b'=').decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + '=' * (-len(s) % 4))


def issue_token(user_id: str, session_version: int, ttl_seconds: int | None = None, now: float | None = None) -> str:
    now = time.time() if now is None else now
    ttl = get_settings().session_ttl_minutes * 60 if ttl_seconds is None else ttl_seconds
    payload = _b64(json.dumps({'uid': user_id, 'sv': session_version, 'iat': int(now), 'exp': int(now + ttl)}, separators=(',', ':')).encode())
    sig = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
    return f'{payload}.{sig}'


def read_token(token: str, now: float | None = None) -> dict | None:
    """Returns claims if signature valid and not expired; otherwise None."""
    try:
        payload, sig = token.split('.', 1)
        good = _b64(hmac.new(_secret(), payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good): return None
        claims = json.loads(_unb64(payload))
        if int(claims['exp']) <= int(time.time() if now is None else now): return None
        return claims
    except (ValueError, KeyError, TypeError):
        return None


# ---------------------------------------------------------------- device cookie (sign-in throttling, OWASP "device cookies")
DEVICE_TTL_S = 180 * 86400


def _email_tag(email: str) -> str:
    return hmac.new(_secret(), b'device-email|' + email.encode(), hashlib.sha256).hexdigest()[:24]


def issue_device(email: str, now: float | None = None) -> str:
    """A browser that signed in successfully to `email` gets this; its later attempts are throttled separately from strangers'."""
    now = time.time() if now is None else now
    payload = _b64(json.dumps({'e': _email_tag(email), 'd': secrets.token_hex(12), 'exp': int(now + DEVICE_TTL_S)}, separators=(',', ':')).encode())
    sig = _b64(hmac.new(_secret(), b'device|' + payload.encode(), hashlib.sha256).digest())
    return f'{payload}.{sig}'


def read_device(token: str | None, email: str, now: float | None = None) -> str | None:
    """Device id if the cookie is authentic, unexpired and was issued for this account; otherwise None."""
    try:
        payload, sig = (token or '').split('.', 1)
        good = _b64(hmac.new(_secret(), b'device|' + payload.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good): return None
        c = json.loads(_unb64(payload))
        if c['e'] != _email_tag(email) or int(c['exp']) <= int(time.time() if now is None else now): return None
        return str(c['d'])
    except (ValueError, KeyError, TypeError):
        return None

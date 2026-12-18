"""Shared-PIN login with a signed, long-lived cookie."""
import hashlib
import hmac
import os
import secrets
import threading
import time

from . import db

COOKIE_NAME = "kh_session"
SESSION_DAYS = int(os.getenv("SESSION_DAYS", "30"))
if not 1 <= SESSION_DAYS <= 400:
    raise ValueError("SESSION_DAYS must be between 1 and 400")
COOKIE_MAX_AGE = SESSION_DAYS * 24 * 3600

_lock = threading.Lock()
_failures = {"count": 0, "until": 0.0}


def _hash_pin(pin: str, salt: str) -> str:
    return hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1).hex()


def valid_pin_format(pin: str) -> bool:
    return isinstance(pin, str) and pin.isdigit() and 4 <= len(pin) <= 12


def pin_is_set(conn) -> bool:
    return db.get_setting(conn, "pin_hash") is not None


def set_pin(conn, pin: str) -> None:
    salt = secrets.token_hex(16)
    db.set_setting(conn, "pin_salt", salt)
    db.set_setting(conn, "pin_hash", _hash_pin(pin, salt))
    # Changing the PIN logs out every other device.
    version = int(db.get_setting(conn, "pin_version", "0")) + 1
    db.set_setting(conn, "pin_version", version)
    if db.get_setting(conn, "secret") is None:
        db.set_setting(conn, "secret", secrets.token_hex(32))
    conn.commit()


def check_pin(conn, pin: str) -> bool:
    salt = db.get_setting(conn, "pin_salt")
    stored = db.get_setting(conn, "pin_hash")
    if not salt or not stored or not isinstance(pin, str):
        return False
    return hmac.compare_digest(_hash_pin(pin, salt), stored)


def lockout_remaining() -> int:
    with _lock:
        return max(0, int(_failures["until"] - time.time() + 0.999))


def register_failure() -> None:
    with _lock:
        _failures["count"] += 1
        if _failures["count"] >= 5:
            _failures["until"] = time.time() + 30
            _failures["count"] = 0


def register_success() -> None:
    with _lock:
        _failures["count"] = 0
        _failures["until"] = 0.0


def _sign(conn, payload: str) -> str:
    secret = db.get_setting(conn, "secret")
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def make_token(conn) -> str:
    payload = f"{int(time.time())}.{db.get_setting(conn, 'pin_version', '0')}"
    return f"{payload}.{_sign(conn, payload)}"


def token_valid(conn, token) -> bool:
    if not token or db.get_setting(conn, "secret") is None:
        return False
    try:
        issued, version, sig = token.split(".")
    except ValueError:
        return False
    payload = f"{issued}.{version}"
    if not hmac.compare_digest(sig, _sign(conn, payload)):
        return False
    if version != db.get_setting(conn, "pin_version", "0"):
        return False
    return time.time() - int(issued) < COOKIE_MAX_AGE

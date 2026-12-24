"""Passwords, login throttling and the console's public address."""
import base64
import hashlib
import hmac
import ipaddress
import os
import threading
import time
from collections import OrderedDict

MIN_PASSWORD = 12
MAX_PASSWORD = 1024
SCRYPT = {"n": 2**15, "r": 8, "p": 3}
MAX_MEMORY = 64 * 1024 * 1024  # scrypt needs 32 MiB with these parameters
_HASHING = threading.BoundedSemaphore(4)  # so a burst of logins cannot use up the memory
_WAITING = threading.BoundedSemaphore(12)  # or the threads that the API also needs


class Busy(ValueError):
    """Too many passwords are being checked at once."""


def base_url() -> str:
    return (os.environ.get("DOCCLASSIFY_BASE_URL") or "http://127.0.0.1:8000").rstrip("/")


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    if not _WAITING.acquire(blocking=False):
        raise Busy("The service is busy. Please try again in a moment.")
    try:
        with _HASHING:
            return hashlib.scrypt(password.encode("utf-8", "surrogatepass"), salt=salt, n=n, r=r, p=p,
                                  maxmem=MAX_MEMORY, dklen=32)
    finally:
        _WAITING.release()


def check_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"Use a password of at least {MIN_PASSWORD} characters")
    if len(password) > MAX_PASSWORD:
        raise ValueError(f"Use a password of at most {MAX_PASSWORD} characters")


def hash_password(password: str) -> str:
    """scrypt$n$r$p$salt$hash, so the parameters can be raised later."""
    salt = os.urandom(16)
    digest = _scrypt(password, salt, **SCRYPT)
    return "$".join(["scrypt", *(str(SCRYPT[name]) for name in "nrp"),
                     base64.b64encode(salt).decode(), base64.b64encode(digest).decode()])


# Checked when there is no account, so an unknown email takes as long as a wrong password.
_NOBODY = "$".join(["scrypt", *(str(SCRYPT[name]) for name in "nrp"),
                    base64.b64encode(bytes(16)).decode(), base64.b64encode(bytes(32)).decode()])


def verify_password(password: str, stored: str | None) -> bool:
    _, n, r, p, salt, digest = (stored or _NOBODY).split("$")
    actual = _scrypt(password[:MAX_PASSWORD], base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(actual, base64.b64decode(digest)) and stored is not None


def _network(address: str) -> str:
    """One person can hold a whole IPv6 /64, so it counts as one address."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else address


class Throttle:
    """Limits login attempts for each email and each client address. In memory, and bounded."""

    def __init__(self, per_email: int = 5, per_address: int = 20, window: float = 900, size: int = 10_000,
                 clock=time.monotonic):
        self._limits = {"email": per_email, "address": per_address}
        self._window, self._size, self._clock = window, size, clock
        self._tries: OrderedDict[tuple[str, str], list[float]] = OrderedDict()
        self._lock = threading.Lock()

    def attempt(self, email: str, address: str) -> bool:
        """Count an attempt and say whether it may go ahead. Refused attempts are not counted."""
        keys = [("email", email[:254]), ("address", _network(address))]
        with self._lock:
            now = self._clock()
            recent = {key: [t for t in self._tries.get(key, ()) if now - t < self._window] for key in keys}
            if any(len(recent[key]) >= self._limits[key[0]] for key in keys):
                return False
            for key in keys:
                self._tries[key] = [*recent[key], now]
                self._tries.move_to_end(key)
            while len(self._tries) > self._size:
                # Forget the oldest that is not blocked, so a flood cannot unblock an account.
                del self._tries[next((key for key, tries in self._tries.items()
                                      if len(tries) < self._limits[key[0]]), next(iter(self._tries)))]
            return True

    def succeeded(self, email: str, address: str) -> None:
        """A right password does not count against anyone."""
        with self._lock:
            self._tries.pop(("email", email[:254]), None)
            if tries := self._tries.get(("address", _network(address))):
                tries.pop()

    def clear(self, email: str) -> None:
        with self._lock:
            self._tries.pop(("email", email[:254]), None)

    def __len__(self) -> int:
        return len(self._tries)

"""Passwords, login throttling and the console's public address."""
import base64
import hashlib
import hmac
import ipaddress
import os
import threading
import time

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
    """`stored` is None for no account and '' for one without a password. Neither is ever right."""
    _, n, r, p, salt, digest = (stored or _NOBODY).split("$")
    actual = _scrypt(password[:MAX_PASSWORD], base64.b64decode(salt), int(n), int(r), int(p))
    return hmac.compare_digest(actual, base64.b64decode(digest)) and bool(stored)


def _network(address: str) -> str:
    """One person can hold a whole IPv6 /64, so it counts as one address."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return address
    return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else address


class Throttle:
    """Limits login attempts for each email and each client address. In memory.

    Tries are counted in a fixed number of slots, picked by a hash with a secret key, so nobody's count
    is ever dropped to make room for another. Names can share a slot, so each has one in every row and
    is blocked only when all of them are full. A flood can then block a few people by chance, but
    never lets anyone guess more often.
    """
    ROWS = 3

    def __init__(self, per_email: int = 5, per_address: int = 20, window: float = 900, size: int = 2**16,
                 clock=time.monotonic):
        self._limits = {"email": per_email, "address": per_address}
        self._window, self._size, self._clock = window, size, clock
        self._key = os.urandom(32)
        self._tries: dict[tuple[str, int, int], list[float]] = {}
        self._swept = clock()
        self._lock = threading.Lock()

    def attempt(self, email: str, address: str) -> bool:
        """Count an attempt and say whether it may go ahead. Refused attempts are not counted."""
        names = [self._slots("email", email[:254]), self._slots("address", _network(address))]
        with self._lock:
            now = self._clock()
            if now - self._swept >= self._window:
                self._tries = {slot: tries for slot, tries in self._tries.items() if now - tries[-1] < self._window}
                self._swept = now
            recent = {slot: [t for t in self._tries.get(slot, ()) if now - t < self._window]
                      for slots in names for slot in slots}
            if any(all(len(recent[slot]) >= self._limits[slot[0]] for slot in slots) for slots in names):
                return False
            for slot, tries in recent.items():
                self._tries[slot] = [*tries, now][-self._limits[slot[0]]:]
            return True

    def _slots(self, kind: str, name: str) -> list[tuple[str, int, int]]:
        digest = hashlib.blake2b(f"{kind} {name}".encode("utf-8", "surrogatepass"), key=self._key).digest()
        return [(kind, row, int.from_bytes(digest[8 * row:8 * row + 8]) % self._size) for row in range(self.ROWS)]

    def succeeded(self, email: str, address: str) -> None:
        """A right password does not count against anyone."""
        self.clear(email)
        with self._lock:
            for slot in self._slots("address", _network(address)):
                if tries := self._tries.pop(slot, [])[:-1]:
                    self._tries[slot] = tries

    def clear(self, email: str) -> None:
        with self._lock:
            for slot in self._slots("email", email[:254]):
                self._tries.pop(slot, None)

    def __len__(self) -> int:
        return len(self._tries)

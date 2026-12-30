"""One password for the whole page. The file holds a hash and a cookie key, never the password."""

import hashlib
import hmac
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from threading import Lock

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .store import atomic_write_text

COOKIE = "__Host-stc"
STAY_SECONDS = 180 * 24 * 3600
MIN_LENGTH = 12
MAX_WRONG = 5
WAIT_SECONDS = 15 * 60
MAX_PASSWORD_BYTES = 1024


class LoginBroken(Exception):
    """The login file exists but can't be used, so nobody gets in."""


class WrongPassword(Exception):
    pass


class TooManyTries(Exception):
    pass


class _Stored(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    salt: str = Field(pattern=r"^[0-9a-f]{32}$")
    hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    key: str = Field(pattern=r"^[0-9a-f]{64}$")


def _hash(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1,
                          maxmem=2**26, dklen=32).hex()


def set_password(path: Path, password: str) -> None:
    """A new cookie key signs out every device."""
    if len(password) < MIN_LENGTH or len(password.encode()) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Use at least {MIN_LENGTH} characters")
    salt = secrets.token_hex(16)
    stored = _Stored(salt=salt, hash=_hash(password, salt), key=secrets.token_hex(32))
    atomic_write_text(path, stored.model_dump_json())  # readable by the owner only


class Login:
    def __init__(self, path: Path, clock: Callable[[], float] = time.time) -> None:
        self._path = path
        self._clock = clock
        self._wrong: dict[str, list[float]] = {}
        self._lock = Lock()

    def _stored(self) -> _Stored | None:
        """Read each time, so a new password counts without a restart."""
        try:
            return _Stored.model_validate_json(self._path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, UnicodeError, ValidationError) as exc:
            raise LoginBroken from exc

    def required(self) -> bool:
        return self._stored() is not None

    def _sign(self, stored: _Stored, expires: str) -> str:
        return hmac.new(bytes.fromhex(stored.key), expires.encode(), hashlib.sha256).hexdigest()

    def allows(self, cookie: str | None) -> bool:
        stored = self._stored()
        expires, _, signature = (cookie or "").partition(".")
        if stored is None or not (expires.isascii() and expires.isdigit() and signature.isascii()):
            return False
        return hmac.compare_digest(signature, self._sign(stored, expires)) and int(expires) > self._clock()

    def sign_in(self, password: str, address: str) -> str:
        """The cookie for the right password. One check at a time, so tries can't race past the limit."""
        with self._lock:
            now = self._clock()
            recent = {who: [t for t in times if t > now - WAIT_SECONDS] for who, times in self._wrong.items()}
            self._wrong = {who: times for who, times in recent.items() if times}
            if len(self._wrong.get(address, [])) >= MAX_WRONG:
                raise TooManyTries
            stored = self._stored()
            if (stored is None or len(password.encode()) > MAX_PASSWORD_BYTES
                    or not hmac.compare_digest(_hash(password, stored.salt), stored.hash)):
                self._wrong.setdefault(address, []).append(now)
                raise WrongPassword
            self._wrong.pop(address, None)
            expires = str(int(now) + STAY_SECONDS)
            return f"{expires}.{self._sign(stored, expires)}"

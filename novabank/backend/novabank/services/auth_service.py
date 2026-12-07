from __future__ import annotations

import re
import secrets
from collections import defaultdict
from collections.abc import Callable

from ..config import Settings
from ..domain.models import Customer, Role
from ..domain.money import parse_non_negative
from ..errors import AuthenticationError, RateLimited, ValidationError
from ..infra.clock import Clock
from ..infra.db import UnitOfWork
from ..infra.security import PasswordHasher, sha256_hex

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class LoginThrottle:
    """In-memory brute-force protection. Dev/test only: it does not work across serverless instances."""

    def __init__(self, clock: Clock, max_failures: int, lockout_seconds: int):
        self._clock, self._max, self._window = clock, max_failures, lockout_seconds
        self._fails: dict[str, list[float]] = defaultdict(list)

    def check(self, key: str) -> None:
        now = self._clock.now()
        self._fails[key] = [t for t in self._fails[key] if t > now - self._window]
        if len(self._fails[key]) >= self._max:
            raise RateLimited("Too many failed attempts. Try again in a few minutes.")

    def failed(self, key: str) -> None:
        self._fails[key].append(self._clock.now())

    def succeeded(self, key: str) -> None:
        self._fails.pop(key, None)


class AuthService:
    def __init__(
        self,
        uow_factory: Callable[..., UnitOfWork],
        hasher: PasswordHasher,
        clock: Clock,
        settings: Settings,
        throttle: LoginThrottle,
    ):
        self._uow, self._hasher, self._clock, self._s, self._throttle = uow_factory, hasher, clock, settings, throttle

    def register(self, name: str, email: str, password: str, acct_type: str = "Savings", deposit=0) -> Customer:
        name, email = (name or "").strip(), (email or "").strip().lower()
        if len(name) < 2:
            raise ValidationError("Enter your full name.")
        if not _EMAIL.match(email):
            raise ValidationError("Enter a valid email.")
        if len(password or "") < 8:
            raise ValidationError("Password must be at least 8 characters.")
        if acct_type not in ("Savings", "Checking"):
            raise ValidationError("Invalid account type.")
        dep = parse_non_negative(deposit)
        if dep > self._s.max_opening_deposit_cents:
            raise ValidationError(
                "Accounts open with a zero balance. Funds are added by the bank after verification."
                if self._s.max_opening_deposit_cents == 0
                else "Opening deposit is too large."
            )
        pw_hash = self._hasher.hash(password)
        with self._uow() as u:
            if u.customers.email_exists(email):
                raise ValidationError("That email is already registered.")
            cid = u.customers.next_customer_id()
            u.customers.add(cid, name, email, acct_type, dep, pw_hash, Role.CUSTOMER, self._clock.now())
            created = u.customers.get(cid)
            assert created is not None
            return created

    def login(self, login: str, password: str) -> tuple[str, Customer]:
        key = (login or "").strip().lower()
        self._throttle.check(key)
        with self._uow() as u:
            c = u.customers.find_by_login(key)
            if not c or not self._hasher.verify(password or "", c.pw_hash):
                self._throttle.failed(key)
                raise AuthenticationError("Invalid account/email or password.")
            self._throttle.succeeded(key)
            token = secrets.token_urlsafe(32)
            now = self._clock.now()
            u.sessions.purge(now)
            u.sessions.add(sha256_hex(token), c.id, now + self._s.session_ttl_seconds)
            return token, c

    def logout(self, token: str) -> None:
        with self._uow() as u:
            u.sessions.delete(sha256_hex(token))

    def resolve(self, token: str) -> Customer:
        with self._uow(write=False) as u:
            cid = u.sessions.resolve(sha256_hex(token), self._clock.now())
            c = u.customers.get(cid) if cid else None
        if not c:
            raise AuthenticationError("Session expired. Please log in again.")
        return c

    def verify_password(self, customer: Customer, password: str) -> bool:
        return self._hasher.verify(password or "", customer.pw_hash)

    @staticmethod
    def conversation_key(token: str) -> str:
        """Stable, non-reversible id for a session's chat memory (never expose the raw token)."""
        return sha256_hex(token)

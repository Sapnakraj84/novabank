from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path
from typing import Protocol


class PasswordHasher(Protocol):
    def hash(self, password: str) -> str: ...
    def verify(self, password: str, stored: str) -> bool: ...


class ScryptHasher:
    def hash(self, password: str) -> str:
        salt = os.urandom(16)
        h = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
        return f"scrypt${salt.hex()}${h.hex()}"

    def verify(self, password: str, stored: str) -> bool:
        try:
            _, salt, digest = stored.split("$")
            calc = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
            return hmac.compare_digest(calc.hex(), digest)
        except Exception:
            return False


class Signer(Protocol):
    def sign(self, message: str) -> str: ...


class HmacSigner:
    def __init__(self, secret: bytes):
        self._secret = secret

    def sign(self, message: str) -> str:
        return hmac.new(self._secret, message.encode(), hashlib.sha256).hexdigest()


def load_secret(configured: str | None, db_path: str, *, allow_generate: bool = True) -> bytes:
    """Env/config secret wins. Dev only: otherwise a random key is generated once next to the DB (0600).
    Production passes allow_generate=False so a missing secret is an error, never a silently new key."""
    if configured:
        return configured.encode()
    if not allow_generate:
        raise RuntimeError("NOVABANK_SECRET is required")
    p = Path(db_path).parent / ".secret"
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text(secrets.token_hex(32))
        try:
            p.chmod(0o600)
        except OSError:
            pass
    return p.read_text().strip().encode()


def sha256_hex(data: bytes | str) -> str:
    return hashlib.sha256(data.encode() if isinstance(data, str) else data).hexdigest()

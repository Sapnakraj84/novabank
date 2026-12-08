"""Typed, immutable configuration. Business rules live here (one place), never inline."""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path

from .domain.fraud import FraudThresholds

_BASE = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class LoanSettings:
    min_balance_cents: int = 10_000_00  # balance needed to qualify
    amount_cents: int = 20_000_00  # loan offered when qualified
    apr_percent: float = 9.0
    term_months: int = 36


@dataclass(frozen=True)
class AgentSettings:
    model: str = "claude-sonnet-5-5"
    max_tokens: int = 800
    max_message_chars: int = 1000
    max_tool_calls_per_turn: int = 6
    recursion_limit: int = 14


@dataclass(frozen=True)
class Settings:
    db_path: str = str(_BASE / "data" / "novabank.db")
    upload_dir: str = str(_BASE / "data" / "uploads")
    environment: str = "development"  # 'production' turns on strict startup validation
    secret: str | None = None  # HMAC key; required in production, never generated there
    database_url: str | None = None  # postgres://... (Neon). If unset, SQLite at db_path (dev/test only)
    redis_url: str | None = None  # Upstash/Redis for the login throttle; in-memory if unset (dev/test only)
    blob_token: str | None = None  # Vercel Blob read/write token; local disk if unset (dev/test only)
    supabase_url: str | None = None  # alternative file store: Supabase Storage (private bucket)
    supabase_service_key: str | None = None
    supabase_bucket: str = "uploads"
    scanner_url: str | None = None  # HTTPS malware-scan service; fail-closed when set
    scanner_token: str | None = None
    origin_secret: str | None = None  # shared with the web gateway; API refuses requests without it
    trust_proxy_headers: bool = False  # read client IP from the gateway's forwarded header
    seed_demo: bool = True  # demo customers + teller with a known password (never in production)
    max_opening_deposit_cents: int = 0  # self-registration can never create money by default
    max_transfer_cents: int = 25_000_00
    approval_ttl_seconds: int = 600
    max_pending_per_user: int = 3
    session_ttl_seconds: int = 8 * 3600
    max_upload_bytes: int = 4 * 1024 * 1024  # below Vercel's 4.5 MB request-body limit
    login_max_failures: int = 5
    login_lockout_seconds: int = 300
    clamd_host: str | None = None
    clamd_port: int = 3310
    loan: LoanSettings = field(default_factory=LoanSettings)
    agent: AgentSettings = field(default_factory=AgentSettings)
    fraud: FraudThresholds = field(default_factory=FraudThresholds)

    @classmethod
    def from_env(cls, **overrides) -> Settings:
        env = os.environ
        base = cls()
        production = env.get("NOVABANK_ENV", "development").lower() == "production"
        s = replace(
            base,
            environment="production" if production else "development",
            db_path=env.get("NOVABANK_DB", base.db_path),
            upload_dir=env.get("NOVABANK_UPLOADS", base.upload_dir),
            secret=env.get("NOVABANK_SECRET"),
            database_url=env.get("DATABASE_URL"),
            redis_url=env.get("REDIS_URL"),
            blob_token=env.get("BLOB_READ_WRITE_TOKEN"),
            supabase_url=env.get("SUPABASE_URL"),
            supabase_service_key=env.get("SUPABASE_SERVICE_ROLE_KEY"),
            supabase_bucket=env.get("SUPABASE_BUCKET", "uploads"),
            scanner_url=env.get("SCANNER_URL"),
            scanner_token=env.get("SCANNER_TOKEN"),
            origin_secret=env.get("ORIGIN_SECRET"),
            trust_proxy_headers=env.get("TRUST_PROXY_HEADERS", "1" if production else "0") == "1",
            seed_demo=env.get("NOVABANK_SEED_DEMO", "0" if production else "1") == "1",
            max_opening_deposit_cents=int(env.get("NOVABANK_MAX_OPENING_DEPOSIT_CENTS", 0)),
            clamd_host=env.get("CLAMD_HOST"),
            clamd_port=int(env.get("CLAMD_PORT", base.clamd_port)),
            agent=replace(base.agent, model=env.get("LLM_MODEL", base.agent.model)),
        )
        s = replace(s, **overrides) if overrides else s
        s.validate()
        return s

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    def validate(self) -> None:
        """Fail fast at startup: production must never run on demo defaults or local-only state."""
        if not self.is_production:
            return
        required = {
            "NOVABANK_SECRET": self.secret,
            "DATABASE_URL": self.database_url,
            "REDIS_URL": self.redis_url,
            "SCANNER_URL": self.scanner_url,
            "ORIGIN_SECRET": self.origin_secret,
        }
        missing = [k for k, v in required.items() if not v]
        problems = [f"missing {', '.join(missing)}"] if missing else []
        if not (self.blob_token or (self.supabase_url and self.supabase_service_key)):
            problems.append(
                "missing a file store: set BLOB_READ_WRITE_TOKEN or SUPABASE_URL + SUPABASE_SERVICE_ROLE_KEY"
            )
        if self.seed_demo:
            problems.append("demo seeding must be disabled")
        if self.secret and len(self.secret) < 32:
            problems.append("NOVABANK_SECRET must be at least 32 characters")
        if self.max_opening_deposit_cents:
            problems.append("opening deposits must be disabled")
        if problems:
            raise RuntimeError("Invalid production configuration: " + "; ".join(problems))

"""Persistence plumbing: schema, seeding and a Unit of Work that owns one transaction and exposes repositories.

Postgres (Neon) is the production backend; SQLite stays for local development and fast tests."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from ..domain.models import Role
from ..domain.seed import DEMO_PASSWORD, SEED_CUSTOMERS
from .pg import PgConn
from .repositories import (
    AuditRepository,
    BeneficiaryRepository,
    CustomerRepository,
    FraudAlertRepository,
    IssueRepository,
    LoanRepository,
    PendingActionRepository,
    SessionRepository,
    TransactionRepository,
    UploadRepository,
)
from .security import PasswordHasher

SCHEMA = """
CREATE TABLE IF NOT EXISTS customers(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
  acct_type TEXT NOT NULL DEFAULT 'Savings', balance_cents INTEGER NOT NULL DEFAULT 0,
  pw_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'customer', created_at REAL NOT NULL,
  CHECK(balance_cents >= 0));
CREATE TABLE IF NOT EXISTS beneficiaries(
  customer_id INTEGER NOT NULL, beneficiary_id INTEGER NOT NULL, PRIMARY KEY(customer_id, beneficiary_id));
CREATE TABLE IF NOT EXISTS txns(
  id TEXT PRIMARY KEY, ts REAL NOT NULL, from_id INTEGER NOT NULL, to_id INTEGER NOT NULL,
  amount_cents INTEGER NOT NULL CHECK(amount_cents > 0), note TEXT DEFAULT '',
  kind TEXT NOT NULL DEFAULT 'transfer', initiated_by TEXT NOT NULL DEFAULT 'customer');
CREATE INDEX IF NOT EXISTS idx_txns_from ON txns(from_id, ts);
CREATE INDEX IF NOT EXISTS idx_txns_to ON txns(to_id, ts);
CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, customer_id INTEGER NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS pending_actions(
  id TEXT PRIMARY KEY, customer_id INTEGER NOT NULL, kind TEXT NOT NULL, payload TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending', created_at REAL NOT NULL, expires_at REAL NOT NULL, resolved_at REAL);
CREATE INDEX IF NOT EXISTS idx_pending_customer ON pending_actions(customer_id, status);
CREATE TABLE IF NOT EXISTS loans(
  id TEXT PRIMARY KEY, customer_id INTEGER NOT NULL, principal_cents INTEGER NOT NULL, apr REAL NOT NULL,
  months INTEGER NOT NULL, monthly_cents INTEGER NOT NULL, status TEXT NOT NULL, contract_hash TEXT NOT NULL,
  signed_name TEXT NOT NULL, signature TEXT NOT NULL, signed_at REAL NOT NULL, signed_ip TEXT, action_id TEXT);
CREATE TABLE IF NOT EXISTS uploads(
  id TEXT PRIMARY KEY, customer_id INTEGER NOT NULL, original_name TEXT NOT NULL, stored_name TEXT NOT NULL,
  mime TEXT NOT NULL, size INTEGER NOT NULL, sha256 TEXT NOT NULL, purpose TEXT NOT NULL,
  scan_status TEXT NOT NULL, created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS issues(
  id TEXT PRIMARY KEY, customer_id INTEGER NOT NULL, txn_id TEXT NOT NULL, description TEXT NOT NULL,
  triage TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', upload_ids TEXT DEFAULT '[]', created_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS fraud_alerts(
  id TEXT PRIMARY KEY, txn_id TEXT NOT NULL UNIQUE, customer_id INTEGER NOT NULL, score INTEGER NOT NULL,
  level TEXT NOT NULL, hits TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', created_at REAL NOT NULL, resolved_at REAL);
CREATE INDEX IF NOT EXISTS idx_fraud_customer ON fraud_alerts(customer_id, status);
CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, event TEXT NOT NULL, actor INTEGER, details TEXT NOT NULL);
"""


def _postgres_schema() -> str:
    """Derive the Postgres DDL from the single SQLite schema; only types and tie-breaker columns differ."""
    ddl = (
        SCHEMA.replace("INTEGER PRIMARY KEY AUTOINCREMENT", "BIGSERIAL PRIMARY KEY")
        .replace("INTEGER", "BIGINT")
        .replace("REAL", "DOUBLE PRECISION")
    )
    for table, last_col in (
        ("txns", "initiated_by TEXT NOT NULL DEFAULT 'customer'"),
        ("pending_actions", "resolved_at DOUBLE PRECISION"),
        ("fraud_alerts", "resolved_at DOUBLE PRECISION"),
        ("issues", "created_at DOUBLE PRECISION NOT NULL"),
        ("uploads", "scan_status TEXT NOT NULL, created_at DOUBLE PRECISION NOT NULL"),
    ):
        marker = f"CREATE TABLE IF NOT EXISTS {table}("
        i = ddl.index(marker)
        j = ddl.index(last_col, i) + len(last_col)
        ddl = ddl[:j] + ", seq BIGSERIAL" + ddl[j:]  # insertion-order tie-breaker (SQLite uses rowid)
    return ddl


POSTGRES_SCHEMA = _postgres_schema()


def is_postgres(target: str) -> bool:
    return target.startswith(("postgres://", "postgresql://"))


class _Uow:
    """One DB transaction. Commits on clean exit, rolls back on any exception.
    Write transactions serialise check-then-act sequences: SQLite takes the write lock up-front (BEGIN IMMEDIATE);
    Postgres locks the rows it reads (SELECT ... FOR UPDATE, see repositories)."""

    def __init__(self, target: str, write: bool = True):
        self._target, self._write = target, write

    def _connect(self) -> Any:
        raise NotImplementedError

    def __enter__(self) -> _Uow:
        self._c = self._connect()
        c = self._c
        self.customers = CustomerRepository(c)
        self.beneficiaries = BeneficiaryRepository(c)
        self.transactions = TransactionRepository(c)
        self.pending = PendingActionRepository(c)
        self.loans = LoanRepository(c)
        self.uploads = UploadRepository(c)
        self.issues = IssueRepository(c)
        self.sessions = SessionRepository(c)
        self.audit = AuditRepository(c)
        self.fraud_alerts = FraudAlertRepository(c)
        return self

    def _commit(self) -> None:
        self._c.commit()

    def _rollback(self) -> None:
        self._c.rollback()

    def __exit__(self, exc_type, exc, tb):
        try:
            self._rollback() if exc_type else self._commit()
        finally:
            self._c.close()
        return False


class SqliteUnitOfWork(_Uow):
    def _connect(self):
        c = sqlite3.connect(self._target, isolation_level=None, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys=ON")
        c.execute("BEGIN IMMEDIATE" if self._write else "BEGIN")
        return c

    def _commit(self) -> None:
        self._c.execute("COMMIT")

    def _rollback(self) -> None:
        self._c.execute("ROLLBACK")


class PostgresUnitOfWork(_Uow):
    def _connect(self):
        return PgConn(self._target, self._write)


UnitOfWork = _Uow  # type alias used in service signatures


class Database:
    def __init__(self, target: str):
        self.target = target
        self.postgres = is_postgres(target)

    @property
    def path(self) -> str:  # kept for callers/tests that treat the target as a file path
        return self.target

    def uow(self, write: bool = True) -> _Uow:
        return (PostgresUnitOfWork if self.postgres else SqliteUnitOfWork)(self.target, write)

    def migrate(self, reset: bool = False) -> None:
        """Create/upgrade the schema (idempotent). In production this runs from CI, never at app start."""
        if self.postgres:
            import psycopg

            with psycopg.connect(self.target, autocommit=True) as c:
                if reset:
                    c.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public")
                c.execute(POSTGRES_SCHEMA)
            return
        p = Path(self.target)
        p.parent.mkdir(parents=True, exist_ok=True)
        if reset and p.exists():
            p.unlink()
        c2 = sqlite3.connect(self.target)
        try:
            c2.executescript(SCHEMA)
            c2.commit()
        finally:
            c2.close()

    def seed_demo(self, hasher: PasswordHasher, now: float) -> None:
        """Demo customers + teller sharing one known password. Development/test only."""
        with self.uow() as u:
            if u.customers.count() == 0:
                now = now - 365 * 86400  # demo accounts look established (new-account fraud rule)
                pw = hasher.hash(DEMO_PASSWORD)
                for cid, name, email, typ, bal in SEED_CUSTOMERS:
                    u.customers.add(cid, name, email, typ, round(bal * 100), pw, Role.CUSTOMER, now)
                u.customers.add(1, "NovaBank Teller", "teller@novabank.example", "Staff", 0, pw, Role.TELLER, now)

    def init(self, hasher: PasswordHasher, now: float, reset: bool = False, seed: bool = True) -> None:
        self.migrate(reset)
        if seed:
            self.seed_demo(hasher, now)

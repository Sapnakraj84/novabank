"""Composition root: the only place concrete classes are wired together (Dependency Injection)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..config import Settings
from ..domain.contract import LoanTerms
from ..domain.fraud import FraudEngine
from ..domain.policies import LoanEligibilityPolicy, TransferPolicy
from ..infra.checkpointer import checkpointer_factory
from ..infra.clock import Clock, SystemClock
from ..infra.db import Database
from ..infra.redis_throttle import RedisLoginThrottle
from ..infra.security import HmacSigner, PasswordHasher, ScryptHasher, load_secret
from ..uploads.scanner import UploadScanner
from ..uploads.storage import BlobFileStore, FileStore, LocalFileStore, SupabaseFileStore
from .account_service import AccountService
from .approval_service import ApprovalService
from .audit_service import AuditService
from .auth_service import AuthService, LoginThrottle
from .document_service import DocumentService
from .fraud_service import FraudService
from .issue_service import IssueService
from .loan_service import LoanService
from .transfer_service import TransferService


@dataclass
class Services:
    settings: Settings
    db: Database
    clock: Clock
    auth: AuthService
    accounts: AccountService
    transfers: TransferService
    approvals: ApprovalService
    loans: LoanService
    documents: DocumentService
    issues: IssueService
    audit: AuditService
    fraud: FraudService
    checkpointer: Callable[[], object | None] = lambda: None  # LangGraph chat-memory saver (None = in-memory)


def _throttle(s: Settings, clock: Clock):
    if s.redis_url:
        import redis

        return RedisLoginThrottle(redis.Redis.from_url(s.redis_url), s.login_max_failures, s.login_lockout_seconds)
    return LoginThrottle(clock, s.login_max_failures, s.login_lockout_seconds)


def build_services(
    settings: Settings | None = None,
    *,
    clock: Clock | None = None,
    hasher: PasswordHasher | None = None,
    store: FileStore | None = None,
    init_db: bool = True,
) -> Services:
    s = settings or Settings.from_env()
    clock = clock or SystemClock()
    hasher = hasher or ScryptHasher()
    db = Database(s.database_url or s.db_path)
    if init_db and not s.is_production:  # production schema is migrated from CI (python -m novabank.migrate)
        db.init(hasher, clock.now(), seed=s.seed_demo)
    uow = db.uow
    signer = HmacSigner(load_secret(s.secret, s.db_path, allow_generate=not s.is_production))
    fraud = FraudService(uow, FraudEngine(s.fraud), clock)
    transfers = TransferService(uow, TransferPolicy.default(s.max_transfer_cents), clock, listeners=[fraud])
    approvals = ApprovalService(uow, transfers, clock, s)
    terms = LoanTerms(s.loan.amount_cents, s.loan.apr_percent, s.loan.term_months)
    loans = LoanService(
        uow,
        approvals,
        LoanEligibilityPolicy(s.loan.min_balance_cents, s.loan.amount_cents),
        terms,
        hasher,
        signer,
        clock,
    )
    scanner = UploadScanner.default(s.max_upload_bytes, s.clamd_host, s.clamd_port, s.scanner_url, s.scanner_token)
    if store is None:
        if s.supabase_url and s.supabase_service_key:
            store = SupabaseFileStore(s.supabase_url, s.supabase_service_key, s.supabase_bucket)
        elif s.blob_token:
            store = BlobFileStore()
        else:
            store = LocalFileStore(s.upload_dir)
    return Services(
        settings=s,
        db=db,
        clock=clock,
        auth=AuthService(uow, hasher, clock, s, _throttle(s, clock)),
        accounts=AccountService(uow),
        transfers=transfers,
        approvals=approvals,
        loans=loans,
        documents=DocumentService(uow, scanner, store, clock),
        issues=IssueService(uow, clock),
        audit=AuditService(uow, clock),
        fraud=fraud,
        checkpointer=checkpointer_factory(s.database_url),
    )

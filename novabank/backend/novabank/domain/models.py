from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum


class Role(StrEnum):
    CUSTOMER = "customer"
    TELLER = "teller"


class ActionKind(StrEnum):
    TRANSFER = "transfer"
    LOAN = "loan"


class ActionStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


@dataclass(frozen=True)
class Customer:
    id: int
    name: str
    email: str
    acct_type: str
    balance_cents: int
    pw_hash: str
    role: Role
    created_at: float


@dataclass(frozen=True)
class Transaction:
    id: str
    ts: float
    from_id: int
    to_id: int
    amount_cents: int
    note: str = ""
    kind: str = "transfer"
    initiated_by: str = "customer"


@dataclass(frozen=True)
class PendingAction:
    id: str
    customer_id: int
    kind: ActionKind
    payload: dict
    status: ActionStatus
    created_at: float
    expires_at: float
    resolved_at: float | None = None


@dataclass(frozen=True)
class Loan:
    id: str
    customer_id: int
    principal_cents: int
    apr: float
    months: int
    monthly_cents: int
    status: str
    contract_hash: str
    signed_name: str
    signature: str
    signed_at: float
    signed_ip: str = ""
    action_id: str = ""


@dataclass(frozen=True)
class Upload:
    id: str
    customer_id: int
    original_name: str
    stored_name: str
    mime: str
    size: int
    sha256: str
    purpose: str
    scan_status: str
    created_at: float


@dataclass(frozen=True)
class Issue:
    id: str
    customer_id: int
    txn_id: str
    description: str
    triage: str
    status: str
    upload_ids: list = field(default_factory=list)
    created_at: float = 0.0


class FraudAlertStatus(StrEnum):
    OPEN = "open"
    CONFIRMED_LEGIT = "confirmed_legit"  # customer: "this was me"
    REPORTED_FRAUD = "reported_fraud"  # customer: "this was not me"


@dataclass(frozen=True)
class FraudAlert:
    id: str
    txn_id: str
    customer_id: int
    score: int
    level: str
    hits: list  # [{"rule","points","reason"}...]
    status: FraudAlertStatus
    created_at: float
    resolved_at: float | None = None

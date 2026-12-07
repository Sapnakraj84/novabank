"""Request/response models and serializers (kept out of routers so they stay thin)."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from ..domain.models import Customer, FraudAlert, Issue, Loan, PendingAction, Transaction, Upload


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterIn(_In):
    name: str = Field(max_length=100)
    email: str = Field(max_length=200)
    password: str = Field(max_length=200)
    type: str = "Savings"
    deposit: float = Field(0, ge=0)


class LoginIn(_In):
    login: str = Field(max_length=200)
    password: str = Field(max_length=200)


class BeneficiaryIn(_In):
    account: int


class TransferIn(_In):
    to: int
    amount: float
    note: str = Field("", max_length=60)


class TellerTransferIn(_In):
    source: int
    target: int
    amount: float


class ChatIn(_In):
    message: str = Field(min_length=1, max_length=1000)


class SignIn(_In):
    signed_name: str = Field(max_length=200)
    agree: bool
    password: str = Field(max_length=200)


def customer_out(c: Customer) -> dict:
    return {
        "id": c.id,
        "name": c.name,
        "email": c.email,
        "type": c.acct_type,
        "role": c.role.value,
        "balance": c.balance_cents / 100,
    }


def transaction_out(t: Transaction, customer_id: int, other_name: str, flag: FraudAlert | None = None) -> dict:
    out = t.from_id == customer_id
    return {
        "id": t.id,
        "ts": t.ts,
        "direction": "out" if out else "in",
        "other_id": t.to_id if out else t.from_id,
        "other_name": other_name,
        "amount": t.amount_cents / 100,
        "note": t.note,
        "kind": t.kind,
        "flag": fraud_out(flag) if flag else None,
    }


def action_out(a: PendingAction) -> dict:
    return {"id": a.id, "kind": a.kind.value, "status": a.status.value, "expires_at": a.expires_at, **a.payload}


def loan_out(loan: Loan) -> dict:
    return {
        "id": loan.id,
        "principal": loan.principal_cents / 100,
        "apr": loan.apr,
        "months": loan.months,
        "monthly": loan.monthly_cents / 100,
        "status": loan.status,
        "signed_at": loan.signed_at,
        "signed_name": loan.signed_name,
    }


def upload_out(u: Upload) -> dict:
    return {
        "id": u.id,
        "name": u.original_name,
        "size": u.size,
        "purpose": u.purpose,
        "scan": u.scan_status,
        "created_at": u.created_at,
    }


def issue_out(i: Issue) -> dict:
    return {
        "id": i.id,
        "txn_id": i.txn_id,
        "description": i.description,
        "triage": i.triage,
        "status": i.status,
        "created_at": i.created_at,
    }


def fraud_out(a: FraudAlert | None) -> dict | None:
    """Compact flag info attached to transfer responses and transaction rows."""
    if a is None:
        return None
    return {
        "alert_id": a.id,
        "level": a.level,
        "score": a.score,
        "status": a.status.value,
        "reasons": [h["reason"] for h in a.hits],
    }


def alert_out(view) -> dict:
    a, t = view.alert, view.txn
    return {
        "id": a.id,
        "txn_id": a.txn_id,
        "level": a.level,
        "score": a.score,
        "status": a.status.value,
        "created_at": a.created_at,
        "resolved_at": a.resolved_at,
        "amount": t.amount_cents / 100,
        "to_id": t.to_id,
        "to_name": view.other_name,
        "ts": t.ts,
        "note": t.note,
        "hits": a.hits,
        "reasons": [h["reason"] for h in a.hits],
    }

"""Repository pattern: each class owns the SQL for one aggregate and returns domain objects."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from ..domain.models import (
    ActionKind,
    ActionStatus,
    Customer,
    FraudAlert,
    FraudAlertStatus,
    Issue,
    Loan,
    PendingAction,
    Role,
    Transaction,
    Upload,
)


class _Repo:
    def __init__(self, conn: Any):
        self.c = conn

    @property
    def _lock(self) -> str:
        """Row lock for check-then-act sequences. SQLite serialises writers (BEGIN IMMEDIATE); Postgres needs it."""
        return " FOR UPDATE" if getattr(self.c, "dialect", "sqlite") == "postgres" and self.c.write else ""


def _customer(r) -> Customer:
    return Customer(
        r["id"],
        r["name"],
        r["email"],
        r["acct_type"],
        r["balance_cents"],
        r["pw_hash"],
        Role(r["role"]),
        r["created_at"],
    )


class CustomerRepository(_Repo):
    def count(self) -> int:
        return self.c.execute("SELECT COUNT(*) FROM customers").fetchone()[0]

    def add(self, cid, name, email, acct_type, balance_cents, pw_hash, role: Role, now) -> None:
        self.c.execute(
            "INSERT INTO customers(id,name,email,acct_type,balance_cents,pw_hash,role,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (cid, name, email, acct_type, balance_cents, pw_hash, role.value, now),
        )

    def next_customer_id(self) -> int:
        if getattr(self.c, "dialect", "sqlite") == "postgres":
            self.c.execute("SELECT pg_advisory_xact_lock(7001)")  # serialise id allocation
        return self.c.execute("SELECT COALESCE(MAX(id),1000)+1 FROM customers").fetchone()[0]

    def get(self, cid: int, role: Role | None = None) -> Customer | None:
        q: str = "SELECT * FROM customers WHERE id=?"
        args: list = [cid]
        if role:
            q, args = q + " AND role=?", [*args, role.value]
        r = self.c.execute(q + self._lock, args).fetchone()
        return _customer(r) if r else None

    def find_by_login(self, key: str) -> Customer | None:
        r = self.c.execute("SELECT * FROM customers WHERE lower(email)=? OR CAST(id AS TEXT)=?", (key, key)).fetchone()
        return _customer(r) if r else None

    def email_exists(self, email: str) -> bool:
        return bool(self.c.execute("SELECT 1 FROM customers WHERE email=?", (email,)).fetchone())

    def list(self, role: Role = Role.CUSTOMER) -> list[Customer]:
        return [_customer(r) for r in self.c.execute("SELECT * FROM customers WHERE role=? ORDER BY id", (role.value,))]

    def lock(self, ids: Sequence[int]) -> None:
        """Lock several accounts in a fixed (ascending) order so concurrent transfers cannot deadlock."""
        for cid in sorted(set(ids)):
            self.c.execute("SELECT id FROM customers WHERE id=?" + self._lock, (cid,)).fetchone()

    def adjust_balance(self, cid: int, delta_cents: int) -> None:
        self.c.execute("UPDATE customers SET balance_cents=balance_cents+? WHERE id=?", (delta_cents, cid))


class BeneficiaryRepository(_Repo):
    def list(self, cid: int) -> list[tuple[int, str]]:
        rows = self.c.execute(
            "SELECT cu.id, cu.name FROM beneficiaries b JOIN customers cu ON cu.id=b.beneficiary_id "
            "WHERE b.customer_id=? ORDER BY cu.id",
            (cid,),
        )
        return [(r["id"], r["name"]) for r in rows]

    def exists(self, cid: int, bid: int) -> bool:
        return bool(
            self.c.execute(
                "SELECT 1 FROM beneficiaries WHERE customer_id=? AND beneficiary_id=?", (cid, bid)
            ).fetchone()
        )

    def add(self, cid: int, bid: int) -> None:
        self.c.execute("INSERT INTO beneficiaries VALUES(?,?)", (cid, bid))

    def remove(self, cid: int, bid: int) -> None:
        self.c.execute("DELETE FROM beneficiaries WHERE customer_id=? AND beneficiary_id=?", (cid, bid))


def _txn(r) -> Transaction:
    return Transaction(
        r["id"], r["ts"], r["from_id"], r["to_id"], r["amount_cents"], r["note"], r["kind"], r["initiated_by"]
    )


class TransactionRepository(_Repo):
    def add(self, t: Transaction) -> None:
        self.c.execute(
            "INSERT INTO txns VALUES(?,?,?,?,?,?,?,?)",
            (t.id, t.ts, t.from_id, t.to_id, t.amount_cents, t.note, t.kind, t.initiated_by),
        )

    def list_for(self, cid: int, limit: int) -> list[Transaction]:
        rows = self.c.execute(
            "SELECT * FROM txns WHERE from_id=? OR to_id=? ORDER BY ts DESC, rowid DESC LIMIT ?", (cid, cid, limit)
        )
        return [_txn(r) for r in rows]

    def get_for(self, cid: int, txn_id: str) -> Transaction | None:
        r = self.c.execute("SELECT * FROM txns WHERE id=? AND (from_id=? OR to_id=?)", (txn_id, cid, cid)).fetchone()
        return _txn(r) if r else None

    def outgoing_since(self, cid: int, since_ts: float, exclude_id: str) -> list[Transaction]:
        rows = self.c.execute(
            "SELECT * FROM txns WHERE from_id=? AND id<>? AND ts>=? ORDER BY ts, rowid", (cid, exclude_id, since_ts)
        )
        return [_txn(r) for r in rows]

    def incoming_since(self, cid: int, since_ts: float, exclude_id: str) -> list[Transaction]:
        rows = self.c.execute(
            "SELECT * FROM txns WHERE to_id=? AND id<>? AND ts>=? ORDER BY ts, rowid", (cid, exclude_id, since_ts)
        )
        return [_txn(r) for r in rows]

    def has_paid(self, cid: int, to_id: int, exclude_id: str) -> bool:
        return bool(
            self.c.execute(
                "SELECT 1 FROM txns WHERE from_id=? AND to_id=? AND id<>? AND kind='transfer'", (cid, to_id, exclude_id)
            ).fetchone()
        )

    def all_for_asc(self, cid: int) -> list[Transaction]:
        rows = self.c.execute("SELECT * FROM txns WHERE from_id=? OR to_id=? ORDER BY ts, rowid", (cid, cid))
        return [_txn(r) for r in rows]

    def has_similar(self, t: Transaction, window_seconds: float) -> bool:
        return bool(
            self.c.execute(
                "SELECT 1 FROM txns WHERE id<>? AND from_id=? AND to_id=? AND amount_cents=? AND ABS(ts-?)<?",
                (t.id, t.from_id, t.to_id, t.amount_cents, t.ts, window_seconds),
            ).fetchone()
        )


def _action(r) -> PendingAction:
    return PendingAction(
        r["id"],
        r["customer_id"],
        ActionKind(r["kind"]),
        json.loads(r["payload"]),
        ActionStatus(r["status"]),
        r["created_at"],
        r["expires_at"],
        r["resolved_at"],
    )


class PendingActionRepository(_Repo):
    def add(self, a: PendingAction) -> None:
        self.c.execute(
            "INSERT INTO pending_actions(id,customer_id,kind,payload,status,created_at,expires_at) VALUES(?,?,?,?,?,?,?)",
            (a.id, a.customer_id, a.kind.value, json.dumps(a.payload), a.status.value, a.created_at, a.expires_at),
        )

    def expire_due(self, now: float) -> None:
        self.c.execute(
            "UPDATE pending_actions SET status='expired', resolved_at=? WHERE status='pending' AND expires_at<?",
            (now, now),
        )

    def get(self, cid: int, aid: str) -> PendingAction | None:
        r = self.c.execute(
            "SELECT * FROM pending_actions WHERE id=? AND customer_id=?" + self._lock, (aid, cid)
        ).fetchone()
        return _action(r) if r else None

    def list_pending(self, cid: int, kind: ActionKind | None = None) -> list[PendingAction]:
        q: str = "SELECT * FROM pending_actions WHERE customer_id=? AND status='pending'"
        args: list = [cid]
        if kind:
            q, args = q + " AND kind=?", [*args, kind.value]
        return [_action(r) for r in self.c.execute(q + " ORDER BY created_at, rowid", args)]

    def set_status(self, aid: str, status: ActionStatus, now: float) -> None:
        self.c.execute("UPDATE pending_actions SET status=?, resolved_at=? WHERE id=?", (status.value, now, aid))


class LoanRepository(_Repo):
    def add(self, loan: Loan) -> None:
        self.c.execute(
            "INSERT INTO loans VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                loan.id,
                loan.customer_id,
                loan.principal_cents,
                loan.apr,
                loan.months,
                loan.monthly_cents,
                loan.status,
                loan.contract_hash,
                loan.signed_name,
                loan.signature,
                loan.signed_at,
                loan.signed_ip,
                loan.action_id,
            ),
        )

    def has_active(self, cid: int) -> bool:
        return bool(self.c.execute("SELECT 1 FROM loans WHERE customer_id=? AND status='active'", (cid,)).fetchone())

    @staticmethod
    def _loan(r) -> Loan:
        return Loan(
            r["id"],
            r["customer_id"],
            r["principal_cents"],
            r["apr"],
            r["months"],
            r["monthly_cents"],
            r["status"],
            r["contract_hash"],
            r["signed_name"],
            r["signature"],
            r["signed_at"],
            r["signed_ip"] or "",
            r["action_id"] or "",
        )

    def list_for(self, cid: int) -> list[Loan]:
        return [
            self._loan(r)
            for r in self.c.execute("SELECT * FROM loans WHERE customer_id=? ORDER BY signed_at DESC", (cid,))
        ]

    def get(self, loan_id: str) -> Loan | None:
        r = self.c.execute("SELECT * FROM loans WHERE id=?", (loan_id,)).fetchone()
        return self._loan(r) if r else None


class UploadRepository(_Repo):
    def add(self, u: Upload) -> None:
        self.c.execute(
            "INSERT INTO uploads VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                u.id,
                u.customer_id,
                u.original_name,
                u.stored_name,
                u.mime,
                u.size,
                u.sha256,
                u.purpose,
                u.scan_status,
                u.created_at,
            ),
        )

    def list_for(self, cid: int) -> list[Upload]:
        return [
            Upload(
                *[
                    r[k]
                    for k in (
                        "id",
                        "customer_id",
                        "original_name",
                        "stored_name",
                        "mime",
                        "size",
                        "sha256",
                        "purpose",
                        "scan_status",
                        "created_at",
                    )
                ]
            )
            for r in self.c.execute(
                "SELECT * FROM uploads WHERE customer_id=? ORDER BY created_at DESC, rowid DESC", (cid,)
            )
        ]

    def is_clean_and_owned(self, cid: int, uid: str) -> bool:
        return bool(
            self.c.execute(
                "SELECT 1 FROM uploads WHERE id=? AND customer_id=? AND scan_status='clean'", (uid, cid)
            ).fetchone()
        )


class IssueRepository(_Repo):
    def add(self, i: Issue) -> None:
        self.c.execute(
            "INSERT INTO issues VALUES(?,?,?,?,?,?,?,?)",
            (i.id, i.customer_id, i.txn_id, i.description, i.triage, i.status, json.dumps(i.upload_ids), i.created_at),
        )

    def list_for(self, cid: int) -> list[Issue]:
        return [
            Issue(
                r["id"],
                r["customer_id"],
                r["txn_id"],
                r["description"],
                r["triage"],
                r["status"],
                json.loads(r["upload_ids"] or "[]"),
                r["created_at"],
            )
            for r in self.c.execute(
                "SELECT * FROM issues WHERE customer_id=? ORDER BY created_at DESC, rowid DESC", (cid,)
            )
        ]


class SessionRepository(_Repo):
    def add(self, token_hash: str, cid: int, expires: float) -> None:
        self.c.execute("INSERT INTO sessions VALUES(?,?,?)", (token_hash, cid, expires))

    def resolve(self, token_hash: str, now: float) -> int | None:
        r = self.c.execute(
            "SELECT customer_id FROM sessions WHERE token_hash=? AND expires>?", (token_hash, now)
        ).fetchone()
        return r["customer_id"] if r else None

    def delete(self, token_hash: str) -> None:
        self.c.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash,))

    def purge(self, now: float) -> None:
        self.c.execute("DELETE FROM sessions WHERE expires<?", (now,))


class AuditRepository(_Repo):
    def add(self, ts: float, event: str, actor: int | None, details: dict) -> None:
        self.c.execute(
            "INSERT INTO audit_log(ts,event,actor,details) VALUES(?,?,?,?)",
            (ts, event, actor, json.dumps(details, default=str)),
        )

    def list(self, limit: int = 100) -> list[dict]:
        return [
            {"ts": r["ts"], "event": r["event"], "actor": r["actor"], "details": json.loads(r["details"])}
            for r in self.c.execute("SELECT * FROM audit_log ORDER BY id DESC LIMIT ?", (limit,))
        ]


def _alert(r) -> FraudAlert:
    return FraudAlert(
        r["id"],
        r["txn_id"],
        r["customer_id"],
        r["score"],
        r["level"],
        json.loads(r["hits"]),
        FraudAlertStatus(r["status"]),
        r["created_at"],
        r["resolved_at"],
    )


class FraudAlertRepository(_Repo):
    def add(self, a: FraudAlert) -> None:
        self.c.execute(
            "INSERT INTO fraud_alerts(id,txn_id,customer_id,score,level,hits,status,created_at) VALUES(?,?,?,?,?,?,?,?)",
            (a.id, a.txn_id, a.customer_id, a.score, a.level, json.dumps(a.hits), a.status.value, a.created_at),
        )

    def exists_for_txn(self, txn_id: str) -> bool:
        return bool(self.c.execute("SELECT 1 FROM fraud_alerts WHERE txn_id=?", (txn_id,)).fetchone())

    def by_txn(self, txn_id: str) -> FraudAlert | None:
        r = self.c.execute("SELECT * FROM fraud_alerts WHERE txn_id=?", (txn_id,)).fetchone()
        return _alert(r) if r else None

    def get(self, cid: int, alert_id: str) -> FraudAlert | None:
        r = self.c.execute("SELECT * FROM fraud_alerts WHERE id=? AND customer_id=?", (alert_id, cid)).fetchone()
        return _alert(r) if r else None

    def list_for(self, cid: int, status: FraudAlertStatus | None = None) -> list[FraudAlert]:
        q: str = "SELECT * FROM fraud_alerts WHERE customer_id=?"
        args: list = [cid]
        if status:
            q, args = q + " AND status=?", [*args, status.value]
        return [_alert(r) for r in self.c.execute(q + " ORDER BY created_at DESC, rowid DESC", args)]

    def set_status(self, alert_id: str, status: FraudAlertStatus, now: float) -> None:
        self.c.execute("UPDATE fraud_alerts SET status=?, resolved_at=? WHERE id=?", (status.value, now, alert_id))

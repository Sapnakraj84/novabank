"""Fraud monitoring use-cases. Detection is the pure `FraudEngine`; this class only gathers context and persists alerts.

* `on_transfer`  – Observer hook called by TransferService *inside the same transaction* for every transfer,
                  so a transfer and its alert commit (or roll back) together.
* `rescan`      – batch re-evaluation of a customer's history; produces the same result as inline checks.
* Customers resolve alerts (`mark_legitimate` / `report_fraud`); the AI assistant can only read them."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from ..domain.fraud import DAY, FraudAssessment, FraudContext, FraudEngine, ensure_alert_open
from ..domain.models import FraudAlert, FraudAlertStatus, Issue, Role, Transaction
from ..errors import NotFound
from ..infra.clock import Clock
from ..infra.db import UnitOfWork
from .common import new_id


@dataclass(frozen=True)
class AlertView:
    alert: FraudAlert
    txn: Transaction
    other_name: str


class FraudService:
    def __init__(self, uow_factory: Callable[..., UnitOfWork], engine: FraudEngine, clock: Clock):
        self._uow, self._engine, self._clock = uow_factory, engine, clock

    # ---------- detection ----------
    def _raise_if_flagged(self, uow: UnitOfWork, txn: Transaction, assessment: FraudAssessment) -> FraudAlert | None:
        if not assessment.flagged or uow.fraud_alerts.exists_for_txn(txn.id):
            return None
        alert = FraudAlert(
            new_id("FRD-", 8).upper(),
            txn.id,
            txn.from_id,
            assessment.score,
            assessment.level.value,
            [{"rule": h.rule, "points": h.points, "reason": h.reason} for h in assessment.hits],
            FraudAlertStatus.OPEN,
            self._clock.now(),
        )
        uow.fraud_alerts.add(alert)
        uow.audit.add(
            self._clock.now(),
            "fraud_alert_raised",
            txn.from_id,
            {
                "alert": alert.id,
                "txn": txn.id,
                "score": alert.score,
                "level": alert.level,
                "rules": [h.rule for h in assessment.hits],
            },
        )
        return alert

    def on_transfer(self, uow: UnitOfWork, txn: Transaction, sender_balance_before_cents: int) -> FraudAlert | None:
        cid, cfg = txn.from_id, self._engine.cfg
        customer = uow.customers.get(cid)
        since = txn.ts - max(cfg.baseline_window_days * DAY, DAY)
        ctx = FraudContext(
            txn=txn,
            balance_before_cents=sender_balance_before_cents,
            known_payee=uow.beneficiaries.exists(cid, txn.to_id) or uow.transactions.has_paid(cid, txn.to_id, txn.id),
            account_age_seconds=txn.ts - (customer.created_at if customer else txn.ts),
            outgoing_history=uow.transactions.outgoing_since(cid, since, txn.id),
            incoming_history=uow.transactions.incoming_since(cid, txn.ts - cfg.passthrough_window_seconds, txn.id),
        )
        return self._raise_if_flagged(uow, txn, self._engine.assess(ctx))

    def rescan(self, cid: int) -> list[FraudAlert]:
        """Re-evaluate every outgoing transfer in chronological order. Idempotent (one alert per transaction)."""
        created: list[FraudAlert] = []
        with self._uow() as u:
            customer = u.customers.get(cid, Role.CUSTOMER)
            if not customer:
                raise NotFound("Account not found.")
            txs = u.transactions.all_for_asc(cid)
            balance, before = customer.balance_cents, {}  # rebuild balance-before by walking backwards
            for t in reversed(txs):
                if t.from_id == cid:
                    balance += t.amount_cents
                    before[t.id] = balance
                else:
                    balance -= t.amount_cents
            for i, t in enumerate(txs):
                if t.from_id != cid or t.kind != "transfer":
                    continue
                earlier = txs[:i]
                ctx = FraudContext(
                    txn=t,
                    balance_before_cents=before[t.id],
                    known_payee=u.beneficiaries.exists(cid, t.to_id)
                    or any(e.from_id == cid and e.to_id == t.to_id and e.kind == "transfer" for e in earlier),
                    account_age_seconds=t.ts - customer.created_at,
                    outgoing_history=[e for e in earlier if e.from_id == cid],
                    incoming_history=[e for e in earlier if e.to_id == cid],
                )
                alert = self._raise_if_flagged(u, t, self._engine.assess(ctx))
                if alert:
                    created.append(alert)
        return created

    # ---------- reading ----------
    def list_alerts(self, cid: int, status: FraudAlertStatus | None = None) -> list[AlertView]:
        with self._uow(write=False) as u:
            names = {c.id: c.name for c in u.customers.list(Role.CUSTOMER)}
            out = []
            for a in u.fraud_alerts.list_for(cid, status):
                t = next((x for x in u.transactions.list_for(cid, 500) if x.id == a.txn_id), None)
                if t:
                    out.append(AlertView(a, t, names.get(t.to_id, str(t.to_id))))
            return out

    def alert_for_txn(self, txn_id: str) -> FraudAlert | None:
        with self._uow(write=False) as u:
            return u.fraud_alerts.by_txn(txn_id)

    def flags_for(self, txn_ids: list[str]) -> dict[str, FraudAlert]:
        with self._uow(write=False) as u:
            return {i: a for i in txn_ids if (a := u.fraud_alerts.by_txn(i))}

    # ---------- customer decisions (humans only) ----------
    def mark_legitimate(self, cid: int, alert_id: str) -> FraudAlert:
        with self._uow() as u:
            a = self._open_alert(u, cid, alert_id)
            u.fraud_alerts.set_status(alert_id, FraudAlertStatus.CONFIRMED_LEGIT, self._clock.now())
            u.audit.add(self._clock.now(), "fraud_alert_confirmed_legit", cid, {"alert": alert_id, "txn": a.txn_id})
            return u.fraud_alerts.get(cid, alert_id)  # type: ignore[return-value]

    def report_fraud(self, cid: int, alert_id: str) -> Issue:
        with self._uow() as u:
            a = self._open_alert(u, cid, alert_id)
            now = self._clock.now()
            u.fraud_alerts.set_status(alert_id, FraudAlertStatus.REPORTED_FRAUD, now)
            issue = Issue(
                new_id("ISS-", 6).upper(),
                cid,
                a.txn_id,
                f"Customer reported fraud on flagged transaction (alert {alert_id}).",
                "customer_reported_fraud",
                "open",
                [],
                now,
            )
            u.issues.add(issue)
            u.audit.add(now, "fraud_reported_by_customer", cid, {"alert": alert_id, "txn": a.txn_id, "issue": issue.id})
            return issue

    @staticmethod
    def _open_alert(u: UnitOfWork, cid: int, alert_id: str) -> FraudAlert:
        a = u.fraud_alerts.get(cid, alert_id)  # ownership is part of the lookup
        if a is None:
            raise NotFound("Alert not found.")
        ensure_alert_open(a.status)
        return a

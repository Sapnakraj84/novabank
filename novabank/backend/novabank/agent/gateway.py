"""Adapter: AgentGateway -> real application services. Only read / propose operations are used.
(`tests/architecture` fails the build if this file ever references an executing method.)"""

from __future__ import annotations

from ..domain.models import FraudAlertStatus
from ..domain.policies import EligibilityDecision
from ..services.container import Services
from .ports import FraudAlertView, LoanProposal, TicketView, TransferProposal, TxnView


class ServicesGateway:
    def __init__(self, services: Services):
        self._s = services

    def get_balance_cents(self, customer_id: int) -> int:
        return self._s.accounts.balance_cents(customer_id)

    def open_fraud_alerts(self, customer_id: int) -> list[FraudAlertView]:
        return [
            FraudAlertView(
                v.alert.id,
                v.alert.txn_id,
                v.alert.level,
                v.alert.score,
                v.txn.amount_cents,
                v.other_name,
                tuple(v.alert.hits and [h["reason"] for h in v.alert.hits]),
            )
            for v in self._s.fraud.list_alerts(customer_id, FraudAlertStatus.OPEN)
        ]

    def recent_transactions(self, customer_id: int, limit: int) -> list[TxnView]:
        return [
            TxnView(t.id, "out" if t.from_id == customer_id else "in", other, t.amount_cents, t.note)
            for t, other in self._s.transfers.history(customer_id, limit)
        ]

    def loan_eligibility(self, customer_id: int) -> EligibilityDecision:
        return self._s.loans.eligibility(customer_id)

    def propose_transfer(self, customer_id: int, to_account: int, amount_cents: int, note: str) -> TransferProposal:
        a, is_ben = self._s.approvals.propose_transfer(customer_id, to_account, amount_cents, note)
        p = a.payload
        return TransferProposal(a.id, p["to_id"], p["to_name"], p["amount_cents"], p["note"], is_ben)

    def propose_loan(self, customer_id: int) -> LoanProposal:
        a = self._s.loans.propose(customer_id)
        p = a.payload
        return LoanProposal(a.id, round(p["principal"] * 100), p["apr"], p["months"], round(p["monthly"] * 100))

    def report_issue(self, customer_id: int, txn_id: str, description: str, document_ids: list[str]) -> TicketView:
        i = self._s.issues.report(customer_id, txn_id, description, document_ids)
        return TicketView(i.id, i.txn_id, i.triage, i.status)

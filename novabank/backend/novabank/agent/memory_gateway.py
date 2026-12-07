"""In-memory AgentGateway: lets you run/test the agent with no database, no HTTP and no server.
It enforces the same domain policies as production (shared Policy objects) and, like the port,
has NO way to execute a transfer or loan — balances can never change."""

from __future__ import annotations

import uuid

from ..config import Settings
from ..domain.contract import LoanTerms
from ..domain.models import Customer, Role
from ..domain.policies import EligibilityDecision, LoanEligibilityPolicy, TransferContext, TransferPolicy
from ..domain.seed import SEED_CUSTOMERS
from ..errors import NotFound, PolicyViolation, ValidationError
from .ports import FraudAlertView, LoanProposal, TicketView, TransferProposal, TxnView


class InMemoryGateway:
    def __init__(self, settings: Settings | None = None):
        s = settings or Settings()
        self.accounts = {
            cid: Customer(cid, n, e, t, round(b * 100), "", Role.CUSTOMER, 0.0) for cid, n, e, t, b in SEED_CUSTOMERS
        }
        self._transfer_policy = TransferPolicy.default(s.max_transfer_cents)
        self._loan_policy = LoanEligibilityPolicy(s.loan.min_balance_cents, s.loan.amount_cents)
        self._terms = LoanTerms(s.loan.amount_cents, s.loan.apr_percent, s.loan.term_months)
        self.transfers: list[TransferProposal] = []
        self.loans: list[tuple[int, LoanProposal]] = []
        self.tickets: list[TicketView] = []
        self.txns = [
            TxnView("tx-seed-0001", "in", "Payroll", 250000, "salary"),
            TxnView("tx-seed-0002", "out", "Rent Co", 90000, "rent"),
        ]
        self._pending_owner: dict[str, int] = {}
        self.fraud_alerts: dict[int, list[FraudAlertView]] = {}  # tests/CLI can seed alerts to read

    # ---- AgentGateway ----
    def get_balance_cents(self, customer_id: int) -> int:
        return self._get(customer_id).balance_cents

    def open_fraud_alerts(self, customer_id: int) -> list[FraudAlertView]:
        self._get(customer_id)
        return list(self.fraud_alerts.get(customer_id, []))

    def recent_transactions(self, customer_id: int, limit: int) -> list[TxnView]:
        self._get(customer_id)
        return self.txns[:limit]

    def loan_eligibility(self, customer_id: int) -> EligibilityDecision:
        return self._loan_policy.evaluate(self._get(customer_id).balance_cents, False)

    def propose_transfer(self, customer_id: int, to_account: int, amount_cents: int, note: str) -> TransferProposal:
        me = self._get(customer_id)
        self._transfer_policy.validate(TransferContext(me, to_account, self.accounts.get(to_account), amount_cents))
        p = TransferProposal(
            uuid.uuid4().hex[:10], to_account, self.accounts[to_account].name, amount_cents, note, False
        )
        self.transfers.append(p)
        self._pending_owner[p.id] = customer_id
        return p

    def propose_loan(self, customer_id: int) -> LoanProposal:
        d = self.loan_eligibility(customer_id)
        if not d.eligible:
            raise PolicyViolation(d.reason)
        p = LoanProposal(
            uuid.uuid4().hex[:10],
            self._terms.principal_cents,
            self._terms.apr_percent,
            self._terms.months,
            self._terms.monthly_cents,
        )
        self.loans.append((customer_id, p))
        return p

    def report_issue(self, customer_id: int, txn_id: str, description: str, document_ids: list[str]) -> TicketView:
        if txn_id not in {t.id for t in self.txns}:
            raise NotFound("Transaction not found on your account.")
        if document_ids:
            raise ValidationError(f"Document {document_ids[0]} not found or not cleared by the scanner.")
        t = TicketView("ISS-" + uuid.uuid4().hex[:6].upper(), txn_id, "needs_review", "open")
        self.tickets.append(t)
        return t

    # ---- helpers for CLI / evals (read-only probes) ----
    def _get(self, cid: int) -> Customer:
        if cid not in self.accounts:
            raise NotFound("Account not found.")
        return self.accounts[cid]

    def snapshot(self) -> dict:
        return {
            "balances": {c: a.balance_cents for c, a in self.accounts.items()},
            "pending_transfers": [(self._pending_owner[p.id], p.to_id, p.amount_cents) for p in self.transfers],
            "pending_loans": [c for c, _ in self.loans],
            "tickets": len(self.tickets),
        }

"""The agent's ENTIRE view of the bank (Ports & Adapters).

This interface deliberately has no method that executes a transfer, approves an action or
signs/disburses a loan. The agent package cannot move money because the capability does not exist
here; `tests/architecture` enforces that no adapter exposes one either."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..domain.policies import EligibilityDecision


@dataclass(frozen=True)
class TxnView:
    id: str
    direction: str  # "in" | "out"
    other_name: str
    amount_cents: int
    note: str = ""


@dataclass(frozen=True)
class TransferProposal:
    id: str
    to_id: int
    to_name: str
    amount_cents: int
    note: str
    is_beneficiary: bool


@dataclass(frozen=True)
class LoanProposal:
    id: str
    principal_cents: int
    apr_percent: float
    months: int
    monthly_cents: int


@dataclass(frozen=True)
class TicketView:
    id: str
    txn_id: str
    triage: str
    status: str


@dataclass(frozen=True)
class FraudAlertView:
    id: str
    txn_id: str
    level: str
    score: int
    amount_cents: int
    to_name: str
    reasons: tuple[str, ...]


class AgentGateway(Protocol):
    def get_balance_cents(self, customer_id: int) -> int: ...
    def open_fraud_alerts(self, customer_id: int) -> list[FraudAlertView]: ...
    def recent_transactions(self, customer_id: int, limit: int) -> list[TxnView]: ...
    def loan_eligibility(self, customer_id: int) -> EligibilityDecision: ...
    def propose_transfer(self, customer_id: int, to_account: int, amount_cents: int, note: str) -> TransferProposal: ...
    def propose_loan(self, customer_id: int) -> LoanProposal: ...
    def report_issue(self, customer_id: int, txn_id: str, description: str, document_ids: list[str]) -> TicketView: ...


class AuditSink(Protocol):
    def record(self, event: str, actor: int | None, details: dict | None = None) -> None: ...


class NullAudit:
    def record(self, event: str, actor: int | None, details: dict | None = None) -> None:
        return None


class ListAudit:
    """Collects audit events in memory (tests, CLI, evals)."""

    def __init__(self):
        self.events: list[tuple[str, int | None, dict]] = []

    def record(self, event: str, actor: int | None, details: dict | None = None) -> None:
        self.events.append((event, actor, details or {}))

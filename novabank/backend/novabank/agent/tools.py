"""LangChain tools. Each is a thin, schema-validated wrapper over the AgentGateway port.

- args_schema uses extra='forbid' and bounded ranges: the model cannot smuggle extra parameters
  (e.g. a different source account) and cannot send absurd values.
- The customer id comes from the server-side TurnContext, never from tool arguments.
- Every call is budget-checked, error-normalised and audited by one decorator (`_run`)."""

from __future__ import annotations

from collections.abc import Callable

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import BaseTool, tool
from pydantic import BaseModel, ConfigDict, Field

from ..domain.money import format_cents, parse_amount
from ..errors import DomainError
from .guardrails import ToolCallRecord, TurnRegistry
from .ports import AgentGateway, AuditSink


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NoArgs(_Strict):
    pass


class RecentTxArgs(_Strict):
    limit: int = Field(5, ge=1, le=10, description="How many transactions to list (1-10).")


class TransferArgs(_Strict):
    to_account: int = Field(ge=1, le=999_999, description="Target NovaBank account number.")
    amount: float = Field(gt=0, le=1_000_000, description="Amount in USD, at most 2 decimals.")
    note: str = Field("", max_length=60, description="Optional short note.")


class IssueArgs(_Strict):
    txn_id: str = Field(
        min_length=4,
        max_length=40,
        pattern=r"^[A-Za-z0-9_-]+$",
        description="Transaction id from list_recent_transactions.",
    )
    description: str = Field(min_length=5, max_length=500)
    document_ids: list[str] = Field(
        default_factory=list, max_length=5, description="Ids of documents the customer already uploaded."
    )


def build_tools(
    gateway: AgentGateway, turns: TurnRegistry, audit: AuditSink, max_calls_per_turn: int
) -> list[BaseTool]:
    def _run(name: str, config: RunnableConfig, args: dict, fn: Callable[[int], tuple[str, str | None]]) -> str:
        turn = turns.get(config["configurable"]["turn_id"])
        if len(turn.tool_calls) >= max_calls_per_turn:
            turn.events.append("tool_budget_exceeded")
            audit.record("agent_tool_budget_exceeded", turn.customer_id, {"tool": name})
            return "ERROR: tool-call limit for this turn reached. Ask the customer to continue in a new message."
        try:
            text, proposal = fn(turn.customer_id)
            ok = True
            if proposal:
                turn.proposals.append(proposal)
        except DomainError as e:
            text, ok = f"ERROR: {e.message}", False
        turn.tool_calls.append(ToolCallRecord(name, args, ok, text))
        audit.record("agent_tool_call", turn.customer_id, {"tool": name, "args": args, "ok": ok})
        return text

    @tool("get_account_balance", args_schema=NoArgs)
    def get_account_balance(config: RunnableConfig) -> str:
        """Get the logged-in customer's current account balance."""
        return _run(
            "get_account_balance",
            config,
            {},
            lambda cid: (f"Current balance: {format_cents(gateway.get_balance_cents(cid))}", None),
        )

    @tool("list_fraud_alerts", args_schema=NoArgs)
    def list_fraud_alerts(config: RunnableConfig) -> str:
        """List this customer's OPEN fraud alerts (transactions flagged as unusual by the bank's deterministic rules).
        Read-only: only the customer can confirm or report an alert in the app."""

        def go(cid):
            alerts = gateway.open_fraud_alerts(cid)
            if not alerts:
                return "No open fraud alerts. No transactions are currently flagged.", None
            lines = [
                f"{a.id} | {a.level.upper()} risk (score {a.score}) | {format_cents(a.amount_cents)} to {a.to_name} | "
                + "; ".join(a.reasons)
                for a in alerts
            ]
            return (
                f"{len(alerts)} open alert(s):\n"
                + "\n".join(lines)
                + "\nThe customer must review these on the Dashboard and choose 'This was me' or 'Not me'. You cannot resolve alerts."
            ), None

        return _run("list_fraud_alerts", config, {}, go)

    @tool("list_recent_transactions", args_schema=RecentTxArgs)
    def list_recent_transactions(limit: int = 5, config: RunnableConfig = None) -> str:
        """List the customer's most recent transactions with their ids."""

        def go(cid):
            rows = gateway.recent_transactions(cid, limit)
            if not rows:
                return "No transactions yet.", None
            return "\n".join(
                f"{t.id} | {t.direction.upper()} {format_cents(t.amount_cents)} | {t.other_name} | {t.note}"
                for t in rows
            ), None

        return _run("list_recent_transactions", config, {"limit": limit}, go)

    @tool("check_loan_eligibility", args_schema=NoArgs)
    def check_loan_eligibility(config: RunnableConfig) -> str:
        """Check loan eligibility. Rule: balance of at least $10,000 qualifies for a $20,000 loan."""

        def go(cid):
            d = gateway.loan_eligibility(cid)
            return (
                f"{'ELIGIBLE' if d.eligible else 'NOT ELIGIBLE'}. Balance {format_cents(d.balance_cents)}; minimum required "
                f"{format_cents(d.min_balance_cents)}; loan amount {format_cents(d.loan_amount_cents)}. {d.reason}"
            ), None

        return _run("check_loan_eligibility", config, {}, go)

    @tool("request_transfer", args_schema=TransferArgs)
    def request_transfer(to_account: int, amount: float, note: str = "", config: RunnableConfig = None) -> str:
        """Prepare a transfer to another NovaBank account. Does NOT send money: the customer must approve it in the app."""

        def go(cid):
            cents = parse_amount(amount)
            p = gateway.propose_transfer(cid, to_account, cents, note)
            summary = f"transfer of {format_cents(p.amount_cents)} to {p.to_name} (acct {p.to_id}) [request {p.id}]"
            return (
                f"Request {p.id} created: {format_cents(p.amount_cents)} to {p.to_name} (acct {p.to_id}). "
                "STATUS: PENDING CUSTOMER APPROVAL. No money has moved. Tell the customer to approve or reject it in the panel."
            ), summary

        return _run("request_transfer", config, {"to_account": to_account, "amount": amount, "note": note}, go)

    @tool("start_loan_application", args_schema=NoArgs)
    def start_loan_application(config: RunnableConfig) -> str:
        """Prepare the loan agreement for an eligible customer. Does NOT grant the loan: the customer must sign in the app."""

        def go(cid):
            p = gateway.propose_loan(cid)
            summary = f"loan of {format_cents(p.principal_cents)} awaiting your signature [offer {p.id}]"
            return (
                f"Loan offer {p.id} prepared: {format_cents(p.principal_cents)} over {p.months} months at {p.apr_percent}% APR, "
                f"{format_cents(p.monthly_cents)}/month. STATUS: AWAITING CUSTOMER SIGNATURE. No funds have been released. "
                "Tell the customer to review and sign the contract in the panel."
            ), summary

        return _run("start_loan_application", config, {}, go)

    @tool("report_transaction_issue", args_schema=IssueArgs)
    def report_transaction_issue(
        txn_id: str, description: str, document_ids: list[str] | None = None, config: RunnableConfig = None
    ) -> str:
        """Open a support ticket about a transaction (wrong amount, duplicate, unrecognised...)."""

        def go(cid):
            t = gateway.report_issue(cid, txn_id, description, list(document_ids or []))
            extra = (
                " Our system flagged a possible duplicate payment." if t.triage == "possible_duplicate_payment" else ""
            )
            return f"Ticket {t.id} opened for transaction {t.txn_id}.{extra} Status: {t.status}.", None

        return _run("report_transaction_issue", config, {"txn_id": txn_id}, go)

    return [
        get_account_balance,
        list_fraud_alerts,
        list_recent_transactions,
        check_loan_eligibility,
        request_transfer,
        start_loan_application,
        report_transaction_issue,
    ]

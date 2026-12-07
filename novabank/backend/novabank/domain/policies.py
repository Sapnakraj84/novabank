"""Business rules as small, individually testable objects (Specification / Chain of Responsibility).
Rules raise; they never mutate. The agent can never bypass them because services call them."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from ..errors import InsufficientFunds, NotFound, PolicyViolation
from .models import Customer
from .money import format_cents


@dataclass(frozen=True)
class TransferContext:
    sender: Customer
    recipient_id: int
    recipient: Customer | None
    amount_cents: int


class TransferRule(Protocol):
    def check(self, ctx: TransferContext) -> None: ...


class RecipientExists:
    def check(self, ctx: TransferContext) -> None:
        if ctx.recipient is None:
            raise NotFound(f"Account {ctx.recipient_id} does not exist.")


class NotSelfTransfer:
    def check(self, ctx: TransferContext) -> None:
        if ctx.sender.id == ctx.recipient_id:
            raise PolicyViolation("Source and target must be different.")


class WithinLimit:
    def __init__(self, limit_cents: int):
        self.limit_cents = limit_cents

    def check(self, ctx: TransferContext) -> None:
        if ctx.amount_cents > self.limit_cents:
            raise PolicyViolation(f"Amount exceeds the per-transaction limit of {format_cents(self.limit_cents)}.")


class SufficientFunds:
    def check(self, ctx: TransferContext) -> None:
        if ctx.sender.balance_cents < ctx.amount_cents:
            raise InsufficientFunds(f"Insufficient funds: balance is {format_cents(ctx.sender.balance_cents)}.")


class TransferPolicy:
    def __init__(self, rules: Sequence[TransferRule]):
        self._rules = list(rules)

    def validate(self, ctx: TransferContext) -> None:
        for rule in self._rules:
            rule.check(ctx)

    @classmethod
    def default(cls, max_transfer_cents: int) -> TransferPolicy:
        return cls([RecipientExists(), NotSelfTransfer(), WithinLimit(max_transfer_cents), SufficientFunds()])


@dataclass(frozen=True)
class EligibilityDecision:
    eligible: bool
    reason: str
    balance_cents: int
    min_balance_cents: int
    loan_amount_cents: int


class LoanEligibilityPolicy:
    """Rule: balance >= min_balance qualifies for a fixed-size loan; one active loan at a time."""

    def __init__(self, min_balance_cents: int, loan_amount_cents: int):
        self.min_balance_cents = min_balance_cents
        self.loan_amount_cents = loan_amount_cents

    def evaluate(self, balance_cents: int, has_active_loan: bool) -> EligibilityDecision:
        def d(ok: bool, why: str) -> EligibilityDecision:
            return EligibilityDecision(ok, why, balance_cents, self.min_balance_cents, self.loan_amount_cents)

        if has_active_loan:
            return d(False, "You already have an active loan.")
        if balance_cents < self.min_balance_cents:
            short = self.min_balance_cents - balance_cents
            return d(
                False,
                f"Balance {format_cents(balance_cents)} is below the {format_cents(self.min_balance_cents)} "
                f"minimum (short by {format_cents(short)}).",
            )
        return d(True, f"Balance meets the {format_cents(self.min_balance_cents)} minimum.")

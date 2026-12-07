"""Deterministic fraud / unusual-activity rules engine (pure: no I/O, no clock, no randomness).

Rule categories follow what retail-bank transaction-monitoring systems typically use:
  amount thresholds · deviation from the customer's own baseline · velocity · new payee · balance drain ·
  structuring just below the $10,000 reporting threshold · rapid pass-through of incoming funds · duplicate
  payments · new-account activity · off-hours activity · round-dollar amounts.

Each rule returns at most one `RuleHit` with points; points are summed (capped at 100) into a risk score.
Same input -> same output, always. Thresholds live in `FraudThresholds` (configurable, never inline).
Not covered because this app has no such data: device/IP/geolocation, payee-account age, sanctions lists, ML scores."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, tzinfo
from enum import StrEnum
from typing import Protocol
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..errors import Conflict
from .models import FraudAlertStatus, Transaction
from .money import format_cents

DAY = 86_400


class RiskLevel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


@dataclass(frozen=True)
class FraudThresholds:
    flag_score: int = 30  # score >= this => flagged / alert raised
    high_score: int = 60  # score >= this => HIGH
    large_amount_cents: int = 5_000_00
    very_large_amount_cents: int = 10_000_00
    new_payee_amount_cents: int = 1_000_00
    baseline_window_days: int = 30
    baseline_min_history: int = 3
    baseline_multiple: float = 4.0
    baseline_min_amount_cents: int = 500_00
    drain_fraction: float = 0.8
    drain_min_amount_cents: int = 1_000_00
    velocity_count: int = 4
    velocity_window_seconds: int = 600
    daily_outbound_cents: int = 15_000_00
    structuring_floor_cents: int = 9_000_00
    reporting_threshold_cents: int = 10_000_00
    split_min_each_cents: int = 3_000_00
    duplicate_window_seconds: int = 600
    passthrough_incoming_min_cents: int = 1_000_00
    passthrough_window_seconds: int = 3600
    passthrough_fraction: float = 0.8
    new_account_days: int = 7
    new_account_amount_cents: int = 1_000_00
    off_hours_start: int = 0  # local hour, inclusive
    off_hours_end: int = 5  # local hour, exclusive
    off_hours_min_amount_cents: int = 500_00
    round_amount_min_cents: int = 2_000_00
    round_unit_cents: int = 500_00
    timezone: str = "America/New_York"  # used only by the off-hours rule


@dataclass(frozen=True)
class RuleHit:
    rule: str
    points: int
    reason: str


@dataclass(frozen=True)
class FraudAssessment:
    score: int
    level: RiskLevel
    flagged: bool
    hits: tuple[RuleHit, ...]


@dataclass(frozen=True)
class FraudContext:
    """Everything a rule may look at. `*_history` contains only transactions strictly *before* `txn`."""

    txn: Transaction
    balance_before_cents: int
    known_payee: bool  # beneficiary now, or paid before
    account_age_seconds: float
    outgoing_history: Sequence[Transaction]  # this customer's earlier outgoing transfers
    incoming_history: Sequence[Transaction]  # earlier incoming transactions


class FraudRule(Protocol):
    name: str

    def evaluate(self, ctx: FraudContext, cfg: FraudThresholds) -> RuleHit | None: ...


def _transfers(txns: Sequence[Transaction]) -> list[Transaction]:
    return [t for t in txns if t.kind == "transfer"]


def _within(txns: Sequence[Transaction], now: float, seconds: float) -> list[Transaction]:
    return [t for t in txns if now - seconds <= t.ts <= now]


class LargeAmount:
    name = "large_amount"

    def evaluate(self, ctx, cfg):
        a = ctx.txn.amount_cents
        if a >= cfg.very_large_amount_cents:
            return RuleHit(
                self.name, 40, f"Very large transfer ({format_cents(a)} ≥ {format_cents(cfg.very_large_amount_cents)})"
            )
        if a >= cfg.large_amount_cents:
            return RuleHit(
                self.name, 25, f"Large transfer ({format_cents(a)} ≥ {format_cents(cfg.large_amount_cents)})"
            )
        return None


class AmountVsBaseline:
    name = "unusual_for_customer"

    def evaluate(self, ctx, cfg):
        prior = _within(_transfers(ctx.outgoing_history), ctx.txn.ts, cfg.baseline_window_days * DAY)
        if len(prior) < cfg.baseline_min_history:
            return None
        avg = sum(t.amount_cents for t in prior) / len(prior)
        a = ctx.txn.amount_cents
        if a >= cfg.baseline_min_amount_cents and a >= cfg.baseline_multiple * avg:
            return RuleHit(
                self.name,
                25,
                f"{a / avg:.1f}× your {cfg.baseline_window_days}-day average transfer of {format_cents(round(avg))}",
            )
        return None


class NewPayeeLargeAmount:
    name = "new_payee_large_amount"

    def evaluate(self, ctx, cfg):
        if not ctx.known_payee and ctx.txn.amount_cents >= cfg.new_payee_amount_cents:
            return RuleHit(self.name, 25, f"First payment to this account ({format_cents(ctx.txn.amount_cents)})")
        return None


class BalanceDrain:
    name = "balance_drain"

    def evaluate(self, ctx, cfg):
        a, bal = ctx.txn.amount_cents, ctx.balance_before_cents
        if bal > 0 and a >= cfg.drain_min_amount_cents and a >= cfg.drain_fraction * bal:
            return RuleHit(self.name, 25, f"Moves {a / bal:.0%} of your available balance")
        return None


class Velocity:
    name = "velocity"

    def evaluate(self, ctx, cfg):
        n = 1 + len(_within(_transfers(ctx.outgoing_history), ctx.txn.ts, cfg.velocity_window_seconds))
        if n >= cfg.velocity_count:
            return RuleHit(self.name, 30, f"{n} transfers within {cfg.velocity_window_seconds // 60} minutes")
        return None


class DailyOutbound:
    name = "daily_outbound_total"

    def evaluate(self, ctx, cfg):
        total = ctx.txn.amount_cents + sum(
            t.amount_cents for t in _within(_transfers(ctx.outgoing_history), ctx.txn.ts, DAY)
        )
        if total >= cfg.daily_outbound_cents:
            return RuleHit(
                self.name, 25, f"{format_cents(total)} sent in 24 hours (≥ {format_cents(cfg.daily_outbound_cents)})"
            )
        return None


class Structuring:
    """Amounts just under the $10,000 reporting threshold, or several transfers that together exceed it."""

    name = "structuring"

    def evaluate(self, ctx, cfg):
        a = ctx.txn.amount_cents
        if cfg.structuring_floor_cents <= a < cfg.reporting_threshold_cents:
            return RuleHit(
                self.name,
                35,
                f"{format_cents(a)} is just below the {format_cents(cfg.reporting_threshold_cents)} reporting threshold",
            )
        if a >= cfg.reporting_threshold_cents or a < cfg.split_min_each_cents:
            return None
        recent = [
            t
            for t in _within(_transfers(ctx.outgoing_history), ctx.txn.ts, DAY)
            if t.amount_cents >= cfg.split_min_each_cents
        ]
        total = a + sum(t.amount_cents for t in recent)
        if (
            recent
            and total >= cfg.reporting_threshold_cents
            and all(t.amount_cents < cfg.reporting_threshold_cents for t in recent)
        ):
            return RuleHit(
                self.name, 35, f"{len(recent) + 1} split transfers totalling {format_cents(total)} in 24 hours"
            )
        return None


class DuplicatePayment:
    name = "duplicate_payment"

    def evaluate(self, ctx, cfg):
        t = ctx.txn
        for o in _within(_transfers(ctx.outgoing_history), t.ts, cfg.duplicate_window_seconds):
            if o.to_id == t.to_id and o.amount_cents == t.amount_cents:
                return RuleHit(self.name, 20, "Same amount to the same account within minutes")
        return None


class RapidPassThrough:
    """Money received and almost immediately sent on (mule / account-takeover pattern). Loan proceeds are excluded."""

    name = "rapid_pass_through"

    def evaluate(self, ctx, cfg):
        incoming = [
            t for t in _within(ctx.incoming_history, ctx.txn.ts, cfg.passthrough_window_seconds) if t.kind == "transfer"
        ]
        total = sum(t.amount_cents for t in incoming)
        if total >= cfg.passthrough_incoming_min_cents and ctx.txn.amount_cents >= cfg.passthrough_fraction * total:
            return RuleHit(
                self.name,
                25,
                f"Sends on {format_cents(ctx.txn.amount_cents)} shortly after receiving {format_cents(total)}",
            )
        return None


class NewAccountActivity:
    name = "new_account"

    def evaluate(self, ctx, cfg):
        if (
            ctx.account_age_seconds < cfg.new_account_days * DAY
            and ctx.txn.amount_cents >= cfg.new_account_amount_cents
        ):
            return RuleHit(
                self.name, 20, f"Large transfer from an account opened less than {cfg.new_account_days} days ago"
            )
        return None


class OffHours:
    name = "off_hours"

    def evaluate(self, ctx, cfg):
        if ctx.txn.amount_cents < cfg.off_hours_min_amount_cents:
            return None
        tz: tzinfo
        try:
            tz = ZoneInfo(cfg.timezone)
        except ZoneInfoNotFoundError:
            tz = UTC
        hour = datetime.fromtimestamp(ctx.txn.ts, tz).hour
        if cfg.off_hours_start <= hour < cfg.off_hours_end:
            return RuleHit(self.name, 10, f"Made at {hour:02d}:00 local time (unusual hours)")
        return None


class RoundAmount:
    name = "round_amount"

    def evaluate(self, ctx, cfg):
        a = ctx.txn.amount_cents
        if a >= cfg.round_amount_min_cents and a % cfg.round_unit_cents == 0:
            return RuleHit(self.name, 5, f"Round-dollar amount ({format_cents(a)})")
        return None


DEFAULT_RULES: tuple[FraudRule, ...] = (
    LargeAmount(),
    AmountVsBaseline(),
    NewPayeeLargeAmount(),
    BalanceDrain(),
    Velocity(),
    DailyOutbound(),
    Structuring(),
    DuplicatePayment(),
    RapidPassThrough(),
    NewAccountActivity(),
    OffHours(),
    RoundAmount(),
)


class FraudEngine:
    def __init__(self, cfg: FraudThresholds | None = None, rules: Sequence[FraudRule] = DEFAULT_RULES):
        self.cfg, self._rules = cfg or FraudThresholds(), list(rules)

    def assess(self, ctx: FraudContext) -> FraudAssessment:
        hits = [h for r in self._rules if (h := r.evaluate(ctx, self.cfg))]
        hits.sort(key=lambda h: (-h.points, h.rule))  # stable, deterministic ordering
        score = min(100, sum(h.points for h in hits))
        level = (
            RiskLevel.HIGH
            if score >= self.cfg.high_score
            else RiskLevel.MEDIUM
            if score >= self.cfg.flag_score
            else RiskLevel.LOW
        )
        return FraudAssessment(score, level, score >= self.cfg.flag_score, tuple(hits))


def ensure_alert_open(status: FraudAlertStatus) -> None:
    if status != FraudAlertStatus.OPEN:
        raise Conflict(f"This alert is already {status.value.replace('_', ' ')}.")

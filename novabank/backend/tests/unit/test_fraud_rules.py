"""Fraud rules are pure functions of their inputs: test each rule in isolation, boundaries, scoring and determinism."""

from datetime import UTC, datetime

import pytest

from novabank.domain.fraud import (
    AmountVsBaseline,
    BalanceDrain,
    DailyOutbound,
    DuplicatePayment,
    FraudContext,
    FraudEngine,
    FraudThresholds,
    LargeAmount,
    NewAccountActivity,
    NewPayeeLargeAmount,
    OffHours,
    RapidPassThrough,
    RiskLevel,
    RoundAmount,
    Structuring,
    Velocity,
    ensure_alert_open,
)
from novabank.domain.models import FraudAlertStatus, Transaction
from novabank.errors import Conflict

CFG = FraudThresholds()
# 2023-11-14 15:00 UTC == 10:00 America/New_York (a normal daytime hour)
T0 = datetime(2023, 11, 14, 15, 0, tzinfo=UTC).timestamp()
D = 100  # cents per dollar


def tx(i, amount, ts=T0, to=2000, frm=1001, kind="transfer"):
    return Transaction(f"t{i}", ts, frm, to, round(amount * D), "", kind, "customer")


def ctx(amount, *, out=(), inc=(), known=True, balance=1_000_000, age_days=365, ts=T0, to=2000):
    return FraudContext(tx(99, amount, ts, to), round(balance * D), known, age_days * 86400, list(out), list(inc))


def hit(rule, c, cfg=CFG):
    return rule.evaluate(c, cfg)


# ---- amount ----
def test_large_amount_tiers_and_boundaries():
    assert hit(LargeAmount(), ctx(4999.99)) is None
    assert hit(LargeAmount(), ctx(5000)).points == 25
    assert hit(LargeAmount(), ctx(9999.99)).points == 25
    assert hit(LargeAmount(), ctx(10000)).points == 40


def test_baseline_needs_history_and_multiple():
    hist = [tx(i, 100, T0 - 3600 * (i + 1)) for i in range(3)]
    assert hit(AmountVsBaseline(), ctx(399.99, out=hist)) is None  # < 4x and < $500
    assert hit(AmountVsBaseline(), ctx(499, out=hist)) is None  # >=4x but below $500 floor
    assert hit(AmountVsBaseline(), ctx(500, out=hist)).rule == "unusual_for_customer"
    assert hit(AmountVsBaseline(), ctx(5000, out=hist[:2])) is None  # not enough history
    old = [tx(i, 100, T0 - 40 * 86400) for i in range(3)]  # outside 30-day window
    assert hit(AmountVsBaseline(), ctx(5000, out=old)) is None


def test_new_payee():
    assert hit(NewPayeeLargeAmount(), ctx(999.99, known=False)) is None
    assert hit(NewPayeeLargeAmount(), ctx(1000, known=False)).points == 25
    assert hit(NewPayeeLargeAmount(), ctx(50000, known=True)) is None


def test_balance_drain():
    assert hit(BalanceDrain(), ctx(1000, balance=1250)).points == 25  # 80% exactly
    assert hit(BalanceDrain(), ctx(999, balance=1000)) is None  # under $1,000 floor
    assert hit(BalanceDrain(), ctx(1000, balance=1251)) is None  # 79.9%
    assert hit(BalanceDrain(), ctx(100, balance=0)) is None


# ---- velocity / totals ----
def test_velocity_counts_current_plus_history_inside_window():
    h = [tx(i, 10, T0 - 60 * (i + 1)) for i in range(3)]
    assert hit(Velocity(), ctx(10, out=h)).points == 30  # 4 in 10 min
    assert hit(Velocity(), ctx(10, out=h[:2])) is None  # only 3
    slow = [tx(i, 10, T0 - 700 - i) for i in range(3)]  # outside the 10-minute window
    assert hit(Velocity(), ctx(10, out=slow)) is None


def test_daily_outbound_total():
    assert hit(DailyOutbound(), ctx(5000, out=[tx(1, 10000, T0 - 3600)])).points == 25
    assert hit(DailyOutbound(), ctx(4999.99, out=[tx(1, 10000, T0 - 3600)])) is None
    assert hit(DailyOutbound(), ctx(5000, out=[tx(1, 10000, T0 - 90000)])) is None  # older than 24h


def test_structuring_just_below_threshold_and_split():
    assert hit(Structuring(), ctx(8999.99)) is None
    assert hit(Structuring(), ctx(9000)).points == 35
    assert hit(Structuring(), ctx(9999.99)).points == 35
    assert hit(Structuring(), ctx(10000)) is None  # at/over threshold is "Large", not structuring
    split = hit(Structuring(), ctx(4000, out=[tx(1, 3500, T0 - 7200), tx(2, 3000, T0 - 3600)]))
    assert split and "split" in split.reason
    assert hit(Structuring(), ctx(4000, out=[tx(1, 2999, T0 - 3600)])) is None  # components too small / total < 10k
    assert hit(Structuring(), ctx(4000, out=[tx(1, 3500, T0 - 90000), tx(2, 3000, T0 - 3600)])) is None  # >24h apart


def test_duplicate_payment():
    assert hit(DuplicatePayment(), ctx(50, out=[tx(1, 50, T0 - 120)])).points == 20
    assert hit(DuplicatePayment(), ctx(50, out=[tx(1, 50, T0 - 120, to=3000)])) is None  # other payee
    assert hit(DuplicatePayment(), ctx(50, out=[tx(1, 51, T0 - 120)])) is None  # other amount
    assert hit(DuplicatePayment(), ctx(50, out=[tx(1, 50, T0 - 601)])) is None  # outside window


def test_rapid_pass_through_ignores_loan_proceeds():
    inc = [tx(1, 5000, T0 - 600, frm=3000, to=1001)]
    assert hit(RapidPassThrough(), ctx(4000, inc=inc)).points == 25  # 80% of incoming
    assert hit(RapidPassThrough(), ctx(3999, inc=inc)) is None
    assert hit(RapidPassThrough(), ctx(4000, inc=[tx(1, 5000, T0 - 7200, frm=3000, to=1001)])) is None  # > 1h ago
    loan = [tx(1, 20000, T0 - 60, frm=0, to=1001, kind="loan_disbursement")]
    assert hit(RapidPassThrough(), ctx(18000, inc=loan)) is None


def test_new_account_and_off_hours_and_round():
    assert hit(NewAccountActivity(), ctx(1000, age_days=6.9)).points == 20
    assert hit(NewAccountActivity(), ctx(1000, age_days=7)) is None
    assert hit(NewAccountActivity(), ctx(999, age_days=1)) is None
    night = datetime(2023, 11, 14, 7, 30, tzinfo=UTC).timestamp()  # 02:30 New York
    assert hit(OffHours(), ctx(500, ts=night)).points == 10
    assert hit(OffHours(), ctx(499, ts=night)) is None
    assert hit(OffHours(), ctx(500)) is None  # 10:00 local
    five = datetime(2023, 11, 14, 10, 0, tzinfo=UTC).timestamp()  # 05:00 New York: end is exclusive
    assert hit(OffHours(), ctx(500, ts=five)) is None
    assert hit(RoundAmount(), ctx(2000)).points == 5
    assert hit(RoundAmount(), ctx(2100)) is None and hit(RoundAmount(), ctx(1500)) is None


def test_off_hours_unknown_timezone_falls_back_to_utc():
    cfg = FraudThresholds(timezone="Not/AZone")
    t = datetime(2023, 11, 14, 2, 0, tzinfo=UTC).timestamp()
    assert OffHours().evaluate(ctx(500, ts=t), cfg).points == 10


# ---- engine ----
def test_everyday_payment_is_not_flagged():
    a = FraudEngine().assess(ctx(50))
    assert (a.score, a.level, a.flagged, a.hits) == (0, RiskLevel.LOW, False, ())


def test_levels_and_flag_threshold():
    e = FraudEngine()
    just_below = e.assess(ctx(4900))  # nothing fires
    assert just_below.score == 0 and not just_below.flagged
    a = e.assess(ctx(5000))  # large (25) + round-dollar (5) = exactly the flag score
    assert a.score == 30 and a.flagged and a.level == RiskLevel.MEDIUM
    b = e.assess(ctx(12000, known=False))  # very large (40) + new payee (25) + round (5)
    assert b.score == 70 and b.level == RiskLevel.HIGH


def test_score_is_capped_at_100_and_hits_sorted():
    c = ctx(9500, known=False, balance=9600, out=[tx(i, 9500, T0 - 30 * i - 5) for i in range(4)], age_days=1)
    a = FraudEngine().assess(c)
    assert a.score == 100
    pts = [h.points for h in a.hits]
    assert pts == sorted(pts, reverse=True)


def test_engine_is_deterministic():
    c = ctx(9500, known=False, out=[tx(1, 9500, T0 - 100)])
    runs = {FraudEngine().assess(c) for _ in range(5)}
    assert len(runs) == 1


def test_thresholds_are_configurable():
    strict = FraudEngine(FraudThresholds(large_amount_cents=100_00, flag_score=20))
    assert strict.assess(ctx(150)).flagged
    assert not FraudEngine().assess(ctx(150)).flagged


def test_alert_state_guard():
    ensure_alert_open(FraudAlertStatus.OPEN)
    for s in (FraudAlertStatus.CONFIRMED_LEGIT, FraudAlertStatus.REPORTED_FRAUD):
        with pytest.raises(Conflict):
            ensure_alert_open(s)

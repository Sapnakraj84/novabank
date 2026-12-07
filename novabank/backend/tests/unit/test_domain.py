import pytest

from novabank.domain.approvals import ensure_transition
from novabank.domain.contract import LoanTerms, build_contract
from novabank.domain.models import ActionStatus, Customer, Role
from novabank.domain.money import format_cents, parse_amount
from novabank.domain.policies import (
    LoanEligibilityPolicy,
    NotSelfTransfer,
    RecipientExists,
    SufficientFunds,
    TransferContext,
    TransferPolicy,
    WithinLimit,
)
from novabank.errors import Conflict, InsufficientFunds, NotFound, PolicyViolation, ValidationError


def cust(i, bal):
    return Customer(i, f"C{i}", f"c{i}@x.com", "Savings", bal, "", Role.CUSTOMER, 0.0)


@pytest.mark.parametrize("v,cents", [("10", 1000), (12.5, 1250), ("0.01", 1), (" 99.99 ", 9999)])
def test_parse_amount_ok(v, cents):
    assert parse_amount(v) == cents


@pytest.mark.parametrize("v", [0, -1, "abc", "1.234", float("nan"), float("inf"), None, "", 0.30000000000000004])
def test_parse_amount_rejects(v):
    with pytest.raises(ValidationError):
        parse_amount(v)


def test_format():
    assert format_cents(1234567) == "$12,345.67"


def test_each_transfer_rule_in_isolation():
    a, b = cust(1, 1000), cust(2, 0)
    with pytest.raises(NotFound):
        RecipientExists().check(TransferContext(a, 9, None, 1))
    with pytest.raises(PolicyViolation):
        NotSelfTransfer().check(TransferContext(a, 1, a, 1))
    with pytest.raises(PolicyViolation):
        WithinLimit(500).check(TransferContext(a, 2, b, 501))
    with pytest.raises(InsufficientFunds):
        SufficientFunds().check(TransferContext(a, 2, b, 1001))
    WithinLimit(500).check(TransferContext(a, 2, b, 500))  # boundary ok
    SufficientFunds().check(TransferContext(a, 2, b, 1000))  # exact balance ok


def test_default_policy_order_and_composition():
    p = TransferPolicy.default(10_000)
    a, b = cust(1, 50_000), cust(2, 0)
    p.validate(TransferContext(a, 2, b, 10_000))
    with pytest.raises(PolicyViolation):
        p.validate(TransferContext(a, 2, b, 10_001))


@pytest.mark.parametrize(
    "bal,active,ok", [(1_000_000, False, True), (999_999, False, False), (5_000_000, True, False), (0, False, False)]
)
def test_loan_policy_boundaries(bal, active, ok):
    d = LoanEligibilityPolicy(1_000_000, 2_000_000).evaluate(bal, active)
    assert d.eligible is ok and d.loan_amount_cents == 2_000_000


def test_state_machine_only_pending_moves():
    ensure_transition(ActionStatus.PENDING, ActionStatus.APPROVED)
    for s in (ActionStatus.APPROVED, ActionStatus.REJECTED, ActionStatus.EXPIRED):
        with pytest.raises(Conflict):
            ensure_transition(s, ActionStatus.APPROVED)


def test_contract_is_deterministic_and_amortised():
    t = LoanTerms(2_000_000, 9.0, 36)
    assert build_contract("A B", 1, t) == build_contract("A B", 1, t)
    assert 63_000 < t.monthly_cents < 64_000  # ~ $635/month
    assert "$20,000.00" in build_contract("A B", 1, t)

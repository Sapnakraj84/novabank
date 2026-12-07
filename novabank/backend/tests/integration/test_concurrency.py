"""Race conditions: the guarantees SQLite gave for free (BEGIN IMMEDIATE) must hold on Postgres too.

Runs on whichever backend the suite is using; run with TEST_DATABASE_URL=postgresql://... for the real thing.
"""

from concurrent.futures import ThreadPoolExecutor

from novabank.domain.models import Role
from novabank.errors import DomainError


def run_all(fns, workers=8):
    def safe(f):
        try:
            return f()
        except DomainError as e:
            return e

    with ThreadPoolExecutor(workers) as ex:
        return list(ex.map(safe, fns))


def total(svc):
    with svc.db.uow(write=False) as u:
        return sum(c.balance_cents for c in u.customers.list(Role.CUSTOMER))


def test_concurrent_transfers_never_overdraw_and_conserve_money(svc):
    before, start = total(svc), svc.accounts.balance_cents(1004)
    results = run_all([lambda: svc.transfers.transfer(1004, 1001, 1000) for _ in range(12)])
    ok = [r for r in results if not isinstance(r, Exception)]
    assert len(ok) == start // 100_000  # exactly what the balance affords
    assert svc.accounts.balance_cents(1004) == start - len(ok) * 100_000 >= 0
    assert total(svc) == before


def test_opposite_direction_transfers_do_not_deadlock(svc):
    before = total(svc)
    fns = [
        (lambda: svc.transfers.transfer(1001, 1002, 100))
        if i % 2
        else (lambda: svc.transfers.transfer(1002, 1001, 100))
        for i in range(40)
    ]
    results = run_all(fns)
    assert not [r for r in results if isinstance(r, Exception) and not isinstance(r, DomainError)]
    assert all(not isinstance(r, Exception) for r in results)  # no deadlock victims, no rejections
    assert total(svc) == before


def test_one_approval_executes_exactly_once(svc):
    pa, _ = svc.approvals.propose_transfer(1001, 1002, 200_00)
    before = svc.accounts.balance_cents(1001)
    results = run_all([lambda: svc.approvals.approve_transfer(1001, pa.id) for _ in range(6)])
    assert sum(1 for r in results if not isinstance(r, Exception)) == 1
    assert svc.accounts.balance_cents(1001) == before - 200_00


def test_concurrent_registrations_get_distinct_ids(svc):
    results = run_all([lambda i=i: svc.auth.register(f"Person {i}", f"p{i}@x.com", "longpassword") for i in range(10)])
    ids = [r.id for r in results if not isinstance(r, Exception)]
    assert len(ids) == 10 and len(set(ids)) == 10


def test_a_loan_action_can_only_be_signed_once(svc):
    from tests.conftest import PW

    c = svc.accounts.get(1001)
    pa = svc.loans.propose(1001)
    before = svc.accounts.balance_cents(1001)
    results = run_all([lambda: svc.loans.sign(1001, pa.id, c.name, True, PW) for _ in range(5)])
    assert sum(1 for r in results if not isinstance(r, Exception)) == 1
    assert svc.accounts.balance_cents(1001) == before + 20_000_00

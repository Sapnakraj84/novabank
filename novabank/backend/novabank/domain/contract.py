from __future__ import annotations

from dataclasses import dataclass

from .money import format_cents


@dataclass(frozen=True)
class LoanTerms:
    principal_cents: int
    apr_percent: float
    months: int

    @property
    def monthly_cents(self) -> int:
        r = self.apr_percent / 1200
        return round(self.principal_cents * r / (1 - (1 + r) ** -self.months))


def build_contract(borrower_name: str, borrower_id: int, t: LoanTerms) -> str:
    m = t.monthly_cents
    return (
        "NOVABANK PERSONAL LOAN AGREEMENT\n\n"
        f"Borrower: {borrower_name} (Account {borrower_id})\n"
        f"Principal: {format_cents(t.principal_cents)}\nAnnual interest rate: {t.apr_percent:.2f}% (fixed)\n"
        f"Term: {t.months} months\nMonthly repayment: {format_cents(m)}\n"
        f"Total repayable: {format_cents(m * t.months)}\n\n"
        "1. The principal will be credited to the Borrower's NovaBank account once this agreement is signed.\n"
        "2. The Borrower agrees to repay in equal monthly instalments, debited from the account above.\n"
        "3. Late or missed instalments may incur fees and affect the Borrower's credit standing.\n"
        "4. The Borrower may repay early without penalty.\n"
        "5. By signing, the Borrower confirms the details above are correct and that this is a legally "
        "binding electronic signature.\n"
    )

from __future__ import annotations

from collections.abc import Callable

from ..domain.contract import LoanTerms, build_contract
from ..domain.models import ActionKind, ActionStatus, Loan, PendingAction, Role, Transaction
from ..domain.policies import EligibilityDecision, LoanEligibilityPolicy
from ..errors import AuthenticationError, NotFound, PolicyViolation, ValidationError
from ..infra.clock import Clock
from ..infra.db import UnitOfWork
from ..infra.security import PasswordHasher, Signer, sha256_hex
from .approval_service import ApprovalService
from .common import new_id


class LoanService:
    def __init__(
        self,
        uow_factory: Callable[..., UnitOfWork],
        approvals: ApprovalService,
        policy: LoanEligibilityPolicy,
        terms: LoanTerms,
        hasher: PasswordHasher,
        signer: Signer,
        clock: Clock,
    ):
        self._uow, self._approvals, self._policy, self._terms = uow_factory, approvals, policy, terms
        self._hasher, self._signer, self._clock = hasher, signer, clock

    def _decide(self, u: UnitOfWork, cid: int) -> EligibilityDecision:
        c = u.customers.get(cid, Role.CUSTOMER)
        if not c:
            raise NotFound("Account not found.")
        return self._policy.evaluate(c.balance_cents, u.loans.has_active(cid))

    def eligibility(self, cid: int) -> EligibilityDecision:
        with self._uow(write=False) as u:
            return self._decide(u, cid)

    # ---- agent-facing: prepare contract only ----
    def propose(self, cid: int) -> PendingAction:
        with self._uow() as u:
            d = self._decide(u, cid)
            if not d.eligible:
                raise PolicyViolation(d.reason)
            u.pending.expire_due(self._clock.now())
            existing = u.pending.list_pending(cid, ActionKind.LOAN)
            if existing:
                return existing[0]
            c = u.customers.get(cid)
            if c is None:
                raise NotFound("Account not found.")
            text = build_contract(c.name, c.id, self._terms)
            payload = {
                "principal": self._terms.principal_cents / 100,
                "apr": self._terms.apr_percent,
                "months": self._terms.months,
                "monthly": self._terms.monthly_cents / 100,
                "contract_text": text,
                "contract_hash": sha256_hex(text),
            }
            a = self._approvals.create(u, cid, ActionKind.LOAN, payload)
            u.audit.add(self._clock.now(), "loan_proposed", cid, {"action": a.id})
            return a

    # ---- human-facing: the ONLY path that disburses a loan ----
    def sign(self, cid: int, aid: str, signed_name: str, agree: bool, password: str, ip: str = "") -> Loan:
        if not agree:
            raise ValidationError("You must tick the box to accept the agreement.")
        with self._uow() as u:
            c = u.customers.get(cid, Role.CUSTOMER)
            if not c:
                raise NotFound("Account not found.")
            if not self._hasher.verify(password or "", c.pw_hash):
                raise AuthenticationError("Password incorrect. Signature not applied.")
            if (signed_name or "").strip().lower() != c.name.strip().lower():
                raise ValidationError(f"Type your full legal name exactly as shown: {c.name}.")
            a = self._approvals.load_pending(u, cid, aid, ActionKind.LOAN)
            p = a.payload
            if sha256_hex(p["contract_text"]) != p["contract_hash"]:
                raise ValidationError("Contract integrity check failed.")
            d = self._decide(u, cid)  # re-check at signing time
            if not d.eligible:
                raise PolicyViolation("No longer eligible: " + d.reason)
            now = self._clock.now()
            principal = round(p["principal"] * 100)
            sig = self._signer.sign(f"{p['contract_hash']}|{cid}|{c.name}|{int(now)}")
            loan = Loan(
                new_id("LN-", 8).upper(),
                cid,
                principal,
                p["apr"],
                p["months"],
                round(p["monthly"] * 100),
                "active",
                p["contract_hash"],
                c.name,
                sig,
                now,
                ip,
                aid,
            )
            u.customers.adjust_balance(cid, principal)
            u.transactions.add(
                Transaction(new_id(n=12), now, 0, cid, principal, f"Loan {loan.id}", "loan_disbursement", "loan_signed")
            )
            u.loans.add(loan)
            u.pending.set_status(aid, ActionStatus.APPROVED, now)
            u.audit.add(now, "loan_signed", cid, {"loan": loan.id, "contract_hash": p["contract_hash"], "ip": ip})
            return loan

    def verify_signature(self, loan_id: str) -> bool:
        with self._uow(write=False) as u:
            loan = u.loans.get(loan_id)
        if not loan:
            return False
        return loan.signature == self._signer.sign(
            f"{loan.contract_hash}|{loan.customer_id}|{loan.signed_name}|{int(loan.signed_at)}"
        )

    def list(self, cid: int) -> list[Loan]:
        with self._uow(write=False) as u:
            return u.loans.list_for(cid)

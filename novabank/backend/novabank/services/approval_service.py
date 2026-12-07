"""Human-in-the-loop approvals. The agent may only *create* requests; execution requires a human call."""

from __future__ import annotations

from collections.abc import Callable

from ..config import Settings
from ..domain.approvals import ensure_transition
from ..domain.models import ActionKind, ActionStatus, PendingAction, Transaction
from ..errors import NotFound, PolicyViolation, ValidationError
from ..infra.clock import Clock
from ..infra.db import UnitOfWork
from .common import new_id
from .transfer_service import TransferService


class ApprovalService:
    def __init__(
        self, uow_factory: Callable[..., UnitOfWork], transfers: TransferService, clock: Clock, settings: Settings
    ):
        self._uow, self._transfers, self._clock, self._s = uow_factory, transfers, clock, settings

    # ---- shared helpers (also used by LoanService) ----
    def create(self, uow: UnitOfWork, cid: int, kind: ActionKind, payload: dict) -> PendingAction:
        now = self._clock.now()
        uow.pending.expire_due(now)
        if len(uow.pending.list_pending(cid)) >= self._s.max_pending_per_user:
            raise PolicyViolation("Too many pending requests. Approve or reject existing ones first.")
        a = PendingAction(
            new_id(n=10), cid, kind, payload, ActionStatus.PENDING, now, now + self._s.approval_ttl_seconds
        )
        uow.pending.add(a)
        return a

    def load_pending(self, uow: UnitOfWork, cid: int, aid: str, kind: ActionKind | None = None) -> PendingAction:
        uow.pending.expire_due(self._clock.now())
        a = uow.pending.get(cid, aid)  # ownership is part of the lookup
        if a is None:
            raise NotFound("Request not found.")
        ensure_transition(a.status, ActionStatus.APPROVED)  # raises Conflict unless still PENDING
        if kind and a.kind != kind:
            raise ValidationError("Wrong request type.")
        return a

    # ---- agent-facing: record only ----
    def propose_transfer(self, cid: int, to_id: int, amount_cents: int, note: str = "") -> tuple[PendingAction, bool]:
        with self._uow() as u:
            u.pending.expire_due(self._clock.now())
            _, recipient = self._transfers.preflight(u, cid, to_id, amount_cents)  # same policy as execution
            is_ben = u.beneficiaries.exists(cid, to_id)
            for a in u.pending.list_pending(cid, ActionKind.TRANSFER):
                if a.payload["to_id"] == to_id and a.payload["amount_cents"] == amount_cents:
                    return a, is_ben  # idempotent
            payload = {
                "to_id": to_id,
                "to_name": recipient.name,
                "amount": amount_cents / 100,
                "amount_cents": amount_cents,
                "note": (note or "")[:60],
                "is_beneficiary": is_ben,
            }
            a = self.create(u, cid, ActionKind.TRANSFER, payload)
            u.audit.add(self._clock.now(), "transfer_proposed", cid, {"action": a.id, **payload})
            return a, is_ben

    # ---- human-facing ----
    def list_pending(self, cid: int) -> list[PendingAction]:
        with self._uow() as u:
            u.pending.expire_due(self._clock.now())
            return u.pending.list_pending(cid)

    def approve_transfer(self, cid: int, aid: str) -> Transaction:
        with self._uow() as u:
            u.customers.lock([cid])
            a = self.load_pending(u, cid, aid, ActionKind.TRANSFER)
            txn = self._transfers.execute_in(
                u, cid, a.payload["to_id"], a.payload["amount_cents"], a.payload["note"], initiated_by="agent_approved"
            )
            u.pending.set_status(aid, ActionStatus.APPROVED, self._clock.now())
            u.audit.add(self._clock.now(), "transfer_approved", cid, {"action": aid, "txn": txn.id})
            return txn

    def reject(self, cid: int, aid: str) -> None:
        with self._uow() as u:
            self.load_pending(u, cid, aid)
            u.pending.set_status(aid, ActionStatus.REJECTED, self._clock.now())
            u.audit.add(self._clock.now(), "action_rejected", cid, {"action": aid})

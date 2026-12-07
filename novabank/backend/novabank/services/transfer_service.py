from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Protocol

from ..domain.models import Customer, Role, Transaction
from ..domain.money import parse_amount
from ..domain.policies import TransferContext, TransferPolicy
from ..errors import NotFound
from ..infra.clock import Clock
from ..infra.db import UnitOfWork
from .common import new_id


class TransferListener(Protocol):
    """Observer: notified inside the transfer's own transaction (e.g. fraud monitoring)."""

    def on_transfer(self, uow: UnitOfWork, txn: Transaction, sender_balance_before_cents: int) -> object: ...


class TransferService:
    """The only place that moves money between accounts. Every path runs the same TransferPolicy."""

    def __init__(
        self,
        uow_factory: Callable[..., UnitOfWork],
        policy: TransferPolicy,
        clock: Clock,
        listeners: Sequence[TransferListener] = (),
    ):
        self._uow, self._policy, self._clock, self._listeners = uow_factory, policy, clock, list(listeners)

    def preflight(
        self, uow: UnitOfWork, sender_id: int, recipient_id: int, amount_cents: int
    ) -> tuple[Customer, Customer]:
        uow.customers.lock([sender_id, recipient_id])  # ascending order: no deadlock between opposite transfers
        sender = uow.customers.get(sender_id, Role.CUSTOMER)
        if sender is None:
            raise NotFound("Account not found.")
        recipient = uow.customers.get(recipient_id, Role.CUSTOMER)
        self._policy.validate(TransferContext(sender, recipient_id, recipient, amount_cents))
        return sender, recipient  # type: ignore[return-value]

    def execute_in(
        self,
        uow: UnitOfWork,
        sender_id: int,
        recipient_id: int,
        amount_cents: int,
        note: str = "",
        *,
        initiated_by: str = "customer",
        kind: str = "transfer",
    ) -> Transaction:
        sender, _ = self.preflight(uow, sender_id, recipient_id, amount_cents)
        uow.customers.adjust_balance(sender_id, -amount_cents)
        uow.customers.adjust_balance(recipient_id, +amount_cents)
        txn = Transaction(
            new_id(n=12),
            self._clock.now(),
            sender_id,
            recipient_id,
            amount_cents,
            (note or "")[:60],
            kind,
            initiated_by,
        )
        uow.transactions.add(txn)
        uow.audit.add(
            self._clock.now(),
            "transfer_executed",
            sender_id,
            {"txn": txn.id, "to": recipient_id, "cents": amount_cents, "by": initiated_by},
        )
        if kind == "transfer":
            for listener in self._listeners:  # same transaction: transfer + alert commit together
                listener.on_transfer(uow, txn, sender.balance_cents)
        return txn

    def transfer(
        self, sender_id: int, recipient_id: int, amount, note: str = "", *, initiated_by: str = "customer"
    ) -> Transaction:
        cents = parse_amount(amount)
        with self._uow() as u:
            return self.execute_in(u, sender_id, recipient_id, cents, note, initiated_by=initiated_by)

    def history(self, cid: int, limit: int = 20) -> list[tuple[Transaction, str]]:
        with self._uow(write=False) as u:
            rows = u.transactions.list_for(cid, limit)
            names = {c.id: c.name for c in u.customers.list(Role.CUSTOMER)}
        out = []
        for t in rows:
            other = t.to_id if t.from_id == cid else t.from_id
            out.append((t, names.get(other, "NovaBank" if other == 0 else str(other))))
        return out

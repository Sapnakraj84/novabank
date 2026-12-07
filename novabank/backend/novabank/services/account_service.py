from __future__ import annotations

from collections.abc import Callable

from ..domain.models import Customer, Role
from ..errors import NotFound, PolicyViolation
from ..infra.db import UnitOfWork


class AccountService:
    def __init__(self, uow_factory: Callable[..., UnitOfWork]):
        self._uow = uow_factory

    def get(self, cid: int) -> Customer:
        with self._uow(write=False) as u:
            c = u.customers.get(cid)
        if not c:
            raise NotFound("Account not found.")
        return c

    def balance_cents(self, cid: int) -> int:
        with self._uow(write=False) as u:
            c = u.customers.get(cid, Role.CUSTOMER)
        if not c:
            raise NotFound("Account not found.")
        return c.balance_cents

    def directory(self) -> list[Customer]:
        with self._uow(write=False) as u:
            return u.customers.list(Role.CUSTOMER)

    def beneficiaries(self, cid: int) -> list[tuple[int, str]]:
        with self._uow(write=False) as u:
            return u.beneficiaries.list(cid)

    def add_beneficiary(self, cid: int, bid: int) -> tuple[int, str]:
        if bid == cid:
            raise PolicyViolation("You can't add your own account.")
        with self._uow() as u:
            target = u.customers.get(bid, Role.CUSTOMER)
            if not target:
                raise NotFound("No account found with that number.")
            if u.beneficiaries.exists(cid, bid):
                raise PolicyViolation("Already in your beneficiary list.")
            u.beneficiaries.add(cid, bid)
            return target.id, target.name

    def remove_beneficiary(self, cid: int, bid: int) -> None:
        with self._uow() as u:
            u.beneficiaries.remove(cid, bid)

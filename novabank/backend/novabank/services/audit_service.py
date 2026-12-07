from __future__ import annotations

from collections.abc import Callable

from ..infra.clock import Clock
from ..infra.db import UnitOfWork


class AuditService:
    """Append-only audit trail. Also satisfies the agent's AuditSink protocol."""

    def __init__(self, uow_factory: Callable[..., UnitOfWork], clock: Clock):
        self._uow, self._clock = uow_factory, clock

    def record(self, event: str, actor: int | None, details: dict | None = None) -> None:
        with self._uow() as u:
            u.audit.add(self._clock.now(), event, actor, details or {})

    def recent(self, limit: int = 100) -> list[dict]:
        with self._uow(write=False) as u:
            return u.audit.list(limit)

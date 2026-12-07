"""Explicit state machine for human-approval requests: only PENDING may move, and only forward."""

from ..errors import Conflict
from .models import ActionStatus

_ALLOWED = {
    ActionStatus.PENDING: {ActionStatus.APPROVED, ActionStatus.REJECTED, ActionStatus.EXPIRED},
}


def ensure_transition(current: ActionStatus, target: ActionStatus) -> None:
    if target not in _ALLOWED.get(current, set()):
        raise Conflict(f"This request is already {current.value}.")

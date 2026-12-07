from __future__ import annotations

from collections.abc import Callable

from ..domain.models import Issue
from ..errors import NotFound, ValidationError
from ..infra.clock import Clock
from ..infra.db import UnitOfWork
from .common import new_id

DUPLICATE_WINDOW_SECONDS = 600


class IssueService:
    def __init__(self, uow_factory: Callable[..., UnitOfWork], clock: Clock):
        self._uow, self._clock = uow_factory, clock

    def report(self, cid: int, txn_id: str, description: str, upload_ids: list[str] | None = None) -> Issue:
        description = (description or "").strip()
        if len(description) < 5:
            raise ValidationError("Please describe the issue.")
        upload_ids = list(upload_ids or [])
        with self._uow() as u:
            t = u.transactions.get_for(cid, txn_id)
            if not t:
                raise NotFound("Transaction not found on your account.")
            for up in upload_ids:
                if not u.uploads.is_clean_and_owned(cid, up):
                    raise ValidationError(f"Document {up} not found or not cleared by the scanner.")
            triage = (
                "possible_duplicate_payment"
                if u.transactions.has_similar(t, DUPLICATE_WINDOW_SECONDS)
                else "needs_review"
            )
            issue = Issue(
                new_id("ISS-", 6).upper(), cid, txn_id, description[:500], triage, "open", upload_ids, self._clock.now()
            )
            u.issues.add(issue)
            u.audit.add(issue.created_at, "issue_opened", cid, {"issue": issue.id, "txn": txn_id, "triage": triage})
            return issue

    def list(self, cid: int) -> list[Issue]:
        with self._uow(write=False) as u:
            return u.issues.list_for(cid)

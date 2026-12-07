from __future__ import annotations

from collections.abc import Callable

from ..domain.models import Upload
from ..errors import UploadRejected
from ..infra.clock import Clock
from ..infra.db import UnitOfWork
from ..infra.security import sha256_hex
from ..uploads.scanner import UploadScanner
from ..uploads.storage import FileStore
from .common import new_id


class DocumentService:
    def __init__(self, uow_factory: Callable[..., UnitOfWork], scanner: UploadScanner, store: FileStore, clock: Clock):
        self._uow, self._scanner, self._store, self._clock = uow_factory, scanner, store, clock

    def upload(self, cid: int, filename: str, data: bytes, purpose: str = "supporting_document") -> Upload:
        try:
            res = self._scanner.scan(filename, data)  # nothing is written before the scan passes
        except UploadRejected as e:
            with self._uow() as u:
                u.audit.add(
                    self._clock.now(), "upload_rejected", cid, {"name": (filename or "")[:80], "reason": e.message}
                )
            raise
        uid = new_id()
        stored = f"{uid}{res.ext}"
        self._store.save(stored, data)
        rec = Upload(
            uid, cid, res.name, stored, res.mime, len(data), sha256_hex(data), purpose[:40], "clean", self._clock.now()
        )
        with self._uow() as u:
            u.uploads.add(rec)
            u.audit.add(rec.created_at, "upload_accepted", cid, {"id": uid, "sha256": rec.sha256})
        return rec

    def list(self, cid: int) -> list[Upload]:
        with self._uow(write=False) as u:
            return u.uploads.list_for(cid)

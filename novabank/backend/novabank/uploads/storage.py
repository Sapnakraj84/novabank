from pathlib import Path
from typing import Protocol


class FileStore(Protocol):
    def save(self, stored_name: str, data: bytes) -> None: ...


class LocalFileStore:
    """Dev/test only: stores under random server-generated names; files are never served or executed."""

    def __init__(self, directory: str):
        self.dir = Path(directory)
        self.dir.mkdir(parents=True, exist_ok=True)

    def save(self, stored_name: str, data: bytes) -> None:
        (self.dir / Path(stored_name).name).write_bytes(data)


class BlobFileStore:
    """Production: a *private* Vercel Blob store. Only already-scanned files reach it, under random names.

    Authenticates with BLOB_READ_WRITE_TOKEN (or OIDC on Vercel) read from the environment by the SDK.
    Files are never overwritten, and nothing here returns a URL: the app does not serve uploads.
    """

    def __init__(self, prefix: str = "uploads", put=None):
        if put is None:
            from vercel.blob.sync import put_blob as put
        self._put, self._prefix = put, prefix.strip("/")

    def save(self, stored_name: str, data: bytes) -> None:
        self._put(
            f"{self._prefix}/{Path(stored_name).name}",
            data,
            access="private",
            content_type="application/octet-stream",  # never let a browser sniff or render it
            allow_overwrite=False,
        )


class SupabaseFileStore:
    """Production alternative: a *private* Supabase Storage bucket (service-role key, server side only).

    Random names, never overwritten (x-upsert=false), no public URL is ever produced or returned.
    A failed write raises, so the upload is refused rather than silently lost.
    """

    def __init__(self, url: str, service_key: str, bucket: str = "uploads", client=None):
        self._base = f"{url.rstrip('/')}/storage/v1/object/{bucket}"
        self._key, self._client = service_key, client

    def save(self, stored_name: str, data: bytes) -> None:
        import httpx

        from ..errors import ServiceUnavailable

        headers = {
            "authorization": f"Bearer {self._key}",
            "apikey": self._key,
            "content-type": "application/octet-stream",  # never let a browser sniff or render it
            "x-upsert": "false",
        }
        try:
            r = (self._client or httpx).post(
                f"{self._base}/{Path(stored_name).name}", content=data, headers=headers, timeout=20
            )
        except httpx.HTTPError:
            raise ServiceUnavailable("File storage is unavailable; upload not saved.") from None
        if r.status_code >= 300:
            raise ServiceUnavailable("File storage rejected the upload; upload not saved.")


class InMemoryFileStore:
    def __init__(self):
        self.files: dict[str, bytes] = {}

    def save(self, stored_name: str, data: bytes) -> None:
        self.files[stored_name] = data

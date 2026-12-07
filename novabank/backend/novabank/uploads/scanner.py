"""Upload scanning as a pipeline of independent rules (Chain of Responsibility) plus per-format
validators (Strategy). Fails closed: anything suspicious or unverifiable is rejected."""

from __future__ import annotations

import os
import re
import socket
import struct
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from ..errors import UploadRejected

ALLOWED_MIME = {".pdf": "application/pdf", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}
DANGEROUS_PARTS = {
    "exe",
    "dll",
    "bat",
    "cmd",
    "com",
    "scr",
    "msi",
    "js",
    "jse",
    "vbs",
    "vbe",
    "wsf",
    "ps1",
    "sh",
    "php",
    "phtml",
    "asp",
    "aspx",
    "jsp",
    "py",
    "pl",
    "rb",
    "jar",
    "apk",
    "app",
    "hta",
    "lnk",
    "html",
    "htm",
    "svg",
    "docm",
    "xlsm",
    "pptm",
    "iso",
    "dmg",
    "bin",
    "elf",
}
EICAR = b"X5O!P%@AP[4\\PZX54(P^)7CC)7}$EICAR-STANDARD-ANTIVIRUS-TEST-FILE!$H+H*"
EXEC_MAGIC = (b"MZ", b"\x7fELF", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa", b"\xcf\xfa\xed\xfe", b"#!")
SCRIPT_MARKERS = (
    b"<?php",
    b"<script",
    b"<%",
    b"javascript:",
    b"vbscript:",
    b"powershell",
    b"cmd.exe",
    b"/bin/sh",
    b"/bin/bash",
    b"eval(",
    b"<iframe",
    b"onerror=",
)
PDF_ACTIVE_NAMES = (
    "javascript",
    "js",
    "openaction",
    "aa",
    "launch",
    "embeddedfile",
    "embeddedfiles",
    "richmedia",
    "xfa",
    "submitform",
    "importdata",
    "gotor",
    "gotoe",
)
MAX_INFLATE = 10 * 1024 * 1024


def sanitize_filename(name: str) -> str:
    name = os.path.basename((name or "").replace("\\", "/")).strip()
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", name)[:120]
    if not name or name.startswith("."):
        raise UploadRejected("Invalid file name.")
    return name


@dataclass(frozen=True)
class ScanContext:
    filename: str  # sanitised
    ext: str
    data: bytes


@dataclass(frozen=True)
class ScanResult:
    name: str
    ext: str
    mime: str


class ScanRule(Protocol):
    def check(self, ctx: ScanContext) -> None: ...


# ---- per-format validators (Strategy) ----
class FormatValidator(Protocol):
    def validate(self, data: bytes) -> None: ...


class PdfValidator:
    def validate(self, data: bytes) -> None:
        if not data.startswith(b"%PDF-"):
            raise UploadRejected("File content is not a valid PDF.")
        if b"%%EOF" not in data[-2048:]:
            raise UploadRejected("Malformed PDF (missing end marker).")
        for blob in (data, *self._inflated_streams(data)):
            # PDF names allow #xx hex escapes (/J#61vaScript) which are used to evade scanners
            norm = re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m.group(1), 16)]), blob)
            for name in PDF_ACTIVE_NAMES:
                if re.search(rb"/" + name.encode() + rb"(?![A-Za-z0-9])", norm, re.I):
                    raise UploadRejected(f"PDF contains active or embedded content (/{name}).")
            if blob.lstrip().startswith(EXEC_MAGIC):
                raise UploadRejected("PDF embeds an executable.")

    @staticmethod
    def _inflated_streams(data: bytes):
        for m in re.finditer(rb"stream\r?\n(.*?)\r?\nendstream", data, re.S):
            d = zlib.decompressobj()
            try:
                out = d.decompress(m.group(1), MAX_INFLATE)
            except zlib.error:
                continue
            if d.unconsumed_tail:
                raise UploadRejected("Compressed stream too large (possible decompression bomb).")
            yield out


class PngValidator:
    def validate(self, data: bytes) -> None:
        if not data.startswith(b"\x89PNG\r\n\x1a\n"):
            raise UploadRejected("File content is not a valid PNG.")
        pos, seen_iend = 8, False
        while pos + 12 <= len(data):
            (length,) = struct.unpack(">I", data[pos : pos + 4])
            ctype, end = data[pos + 4 : pos + 8], pos + 12 + length
            if end > len(data):
                raise UploadRejected("Corrupt PNG.")
            if zlib.crc32(data[pos + 4 : end - 4]) & 0xFFFFFFFF != struct.unpack(">I", data[end - 4 : end])[0]:
                raise UploadRejected("Corrupt PNG (bad checksum).")
            pos = end
            if ctype == b"IEND":
                seen_iend = True
                break
        if not seen_iend:
            raise UploadRejected("Corrupt PNG (no end chunk).")
        if data[pos:].strip(b"\x00\r\n \t"):
            raise UploadRejected("Data appended after image end (possible polyglot file).")


class JpegValidator:
    def validate(self, data: bytes) -> None:
        if not data.startswith(b"\xff\xd8\xff"):
            raise UploadRejected("File content is not a valid JPEG.")
        idx = data.rfind(b"\xff\xd9")
        if idx == -1:
            raise UploadRejected("Corrupt JPEG (no end marker).")
        if data[idx + 2 :].strip(b"\x00\r\n \t"):
            raise UploadRejected("Data appended after image end (possible polyglot file).")


DEFAULT_VALIDATORS: dict[str, FormatValidator] = {
    ".pdf": PdfValidator(),
    ".png": PngValidator(),
    ".jpg": JpegValidator(),
    ".jpeg": JpegValidator(),
}


# ---- pipeline rules ----
class NonEmptyRule:
    def check(self, ctx):
        if not ctx.data:
            raise UploadRejected("Empty file.")


class MaxSizeRule:
    def __init__(self, max_bytes: int):
        self.max_bytes = max_bytes

    def check(self, ctx):
        if len(ctx.data) > self.max_bytes:
            raise UploadRejected(f"File too large (max {self.max_bytes // (1024 * 1024)} MB).")


class ExtensionRule:
    def check(self, ctx):
        parts = ctx.filename.lower().split(".")
        if ctx.ext not in ALLOWED_MIME:
            raise UploadRejected("File type not allowed. Only PDF, PNG and JPG are accepted.")
        if any(p in DANGEROUS_PARTS for p in parts[1:-1]):
            raise UploadRejected("Suspicious double file extension.")


class KnownMalwareRule:
    def check(self, ctx):
        if EICAR in ctx.data:
            raise UploadRejected("Malware signature detected (EICAR test file).")


class FormatRule:
    def __init__(self, validators: dict[str, FormatValidator] = DEFAULT_VALIDATORS):
        self.validators = validators

    def check(self, ctx):
        self.validators[ctx.ext].validate(ctx.data)


class ScriptMarkerRule:
    def check(self, ctx):
        low = ctx.data.lower()
        markers = SCRIPT_MARKERS if ctx.ext != ".pdf" else (b"<?php", b"<script", b"powershell", b"cmd.exe")
        if any(m in low for m in markers):
            raise UploadRejected("Embedded script content detected.")


class ClamAvRule:
    """Optional external AV (clamd INSTREAM). If configured but unreachable, the upload is refused."""

    def __init__(self, host: str, port: int = 3310):
        self.host, self.port = host, port

    def check(self, ctx):
        try:
            with socket.create_connection((self.host, self.port), timeout=10) as s:
                s.sendall(b"zINSTREAM\0")
                for i in range(0, len(ctx.data), 8192):
                    chunk = ctx.data[i : i + 8192]
                    s.sendall(struct.pack("!I", len(chunk)) + chunk)
                s.sendall(struct.pack("!I", 0))
                resp = s.recv(4096).decode(errors="ignore")
        except OSError:
            raise UploadRejected("Virus scanner unavailable; upload refused (fail-closed).") from None
        if "FOUND" in resp:
            raise UploadRejected("Antivirus flagged this file as malicious.")
        if "OK" not in resp:
            raise UploadRejected("Antivirus scan inconclusive; upload refused.")


class HttpScanRule:
    """External scan service (ClamAV behind HTTPS). Any failure, timeout or odd answer refuses the upload.

    Contract: POST {url}/scan with the raw bytes and `Authorization: Bearer <token>`;
    200 + {"status": "clean"} passes, {"status": "infected"} rejects, everything else rejects.
    """

    def __init__(self, url: str, token: str | None = None, timeout: float = 15.0, client=None):
        self._url, self._token, self._timeout, self._client = url.rstrip("/") + "/scan", token, timeout, client

    def check(self, ctx):
        import httpx

        headers = {"content-type": "application/octet-stream"}
        if self._token:
            headers["authorization"] = f"Bearer {self._token}"
        try:
            post = (self._client or httpx).post
            r = post(self._url, content=ctx.data, headers=headers, timeout=self._timeout)
            body = r.json() if r.status_code == 200 else {}
        except (httpx.HTTPError, ValueError):
            raise UploadRejected("Virus scanner unavailable; upload refused (fail-closed).") from None
        status = body.get("status") if isinstance(body, dict) else None
        if status == "infected":
            raise UploadRejected("Antivirus flagged this file as malicious.")
        if status != "clean":
            raise UploadRejected("Antivirus scan inconclusive; upload refused.")


class UploadScanner:
    def __init__(self, rules: Sequence[ScanRule]):
        self._rules = list(rules)

    def scan(self, filename: str, data: bytes) -> ScanResult:
        name = sanitize_filename(filename)
        ext = "." + name.lower().rsplit(".", 1)[-1] if "." in name else ""
        ctx = ScanContext(name, ext, data)
        for rule in self._rules:
            rule.check(ctx)
        return ScanResult(name, ext, ALLOWED_MIME[ext])

    @classmethod
    def default(
        cls,
        max_bytes: int,
        clamd_host: str | None = None,
        clamd_port: int = 3310,
        scanner_url: str | None = None,
        scanner_token: str | None = None,
    ) -> UploadScanner:
        rules: list[ScanRule] = [
            NonEmptyRule(),
            MaxSizeRule(max_bytes),
            ExtensionRule(),
            KnownMalwareRule(),
            FormatRule(),
            ScriptMarkerRule(),
        ]
        if scanner_url:
            rules.append(HttpScanRule(scanner_url, scanner_token))
        elif clamd_host:
            rules.append(ClamAvRule(clamd_host, clamd_port))
        return cls(rules)

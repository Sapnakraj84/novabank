"""Malware-scan service: a thin authenticated HTTPS front for a ClamAV daemon.

POST /scan  (raw bytes, `Authorization: Bearer $SCANNER_TOKEN`)  ->  {"status": "clean" | "infected"}
Anything else (bad token, scanner down, odd reply) is an error status; NovaBank treats that as "refuse the upload".
Run in the same container as clamd (see Dockerfile). Host on Cloud Run, Fargate or Fly.io.
"""

import hmac
import os
import socket
import struct

from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI(title="NovaBank scan service")
TOKEN = os.environ["SCANNER_TOKEN"]
CLAMD = (os.getenv("CLAMD_HOST", "127.0.0.1"), int(os.getenv("CLAMD_PORT", "3310")))
MAX_BYTES = 8 * 1024 * 1024


def clamd_scan(data: bytes) -> str:
    with socket.create_connection(CLAMD, timeout=20) as s:
        s.sendall(b"zINSTREAM\0")
        for i in range(0, len(data), 8192):
            chunk = data[i : i + 8192]
            s.sendall(struct.pack("!I", len(chunk)) + chunk)
        s.sendall(struct.pack("!I", 0))
        return s.recv(4096).decode(errors="ignore")


@app.get("/healthz")
def healthz():
    return {"status": "ok"}


@app.post("/scan")
async def scan(request: Request, authorization: str = Header(default="")):
    if not hmac.compare_digest(authorization.encode(), f"Bearer {TOKEN}".encode()):
        raise HTTPException(401, "unauthorized")
    data = await request.body()
    if not data or len(data) > MAX_BYTES:
        raise HTTPException(413, "bad size")
    try:
        reply = clamd_scan(data)
    except OSError:
        raise HTTPException(503, "scanner unavailable") from None
    if "FOUND" in reply:
        return {"status": "infected"}
    if "OK" in reply:
        return {"status": "clean"}
    raise HTTPException(502, "inconclusive")

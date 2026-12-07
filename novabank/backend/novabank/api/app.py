"""Application factory (so tests can build isolated apps) + cross-cutting concerns in one place."""

from __future__ import annotations

import hmac
import logging
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from ..errors import DomainError
from ..services.container import Services, build_services
from .routers import accounts, assistant, auth, documents, fraud

log = logging.getLogger("novabank.api")


def create_app(services: Services | None = None, agent=None) -> FastAPI:
    app = FastAPI(title="NovaBank API", version="2.0")
    app.state.services = services or build_services()
    app.state.agent = agent

    @app.exception_handler(DomainError)
    async def domain_error(_: Request, e: DomainError):
        return JSONResponse({"detail": e.message, "code": e.code}, status_code=e.http_status)

    origin_secret = app.state.services.settings.origin_secret

    @app.middleware("http")
    async def origin_lock(request: Request, call_next):
        """Only the web gateway (which adds this header) may reach the API; /healthz stays open for monitors."""
        if origin_secret and request.url.path != "/healthz":
            sent = request.headers.get("x-origin-secret", "")
            if not hmac.compare_digest(sent.encode(), origin_secret.encode()):
                return JSONResponse({"detail": "Forbidden", "code": "forbidden_origin"}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def cross_cutting(request: Request, call_next):
        rid = request.headers.get("x-request-id") or uuid.uuid4().hex[:12]
        t0 = time.perf_counter()
        response = await call_next(request)
        response.headers["x-request-id"] = rid
        response.headers["x-content-type-options"] = "nosniff"
        response.headers["cache-control"] = "no-store"
        log.info(
            "%s %s -> %s %.0fms rid=%s",
            request.method,
            request.url.path,
            response.status_code,
            (time.perf_counter() - t0) * 1000,
            rid,
        )
        return response

    @app.get("/healthz")
    def healthz():
        return {"status": "ok"}

    for r in (auth.router, accounts.router, assistant.router, documents.router, fraud.router):
        app.include_router(r)
    return app

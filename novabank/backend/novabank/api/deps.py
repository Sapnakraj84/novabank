from __future__ import annotations

from fastapi import Depends, Header, Request

from ..domain.models import Customer, Role
from ..errors import AuthenticationError, PermissionDenied
from ..services.container import Services


def get_services(request: Request) -> Services:
    return request.app.state.services


def bearer_token(authorization: str = Header(default="")) -> str:
    if not authorization.startswith("Bearer "):
        raise AuthenticationError("Not logged in.")
    return authorization[7:]


def current_user(token: str = Depends(bearer_token), svc: Services = Depends(get_services)) -> Customer:
    return svc.auth.resolve(token)


def require_customer(user: Customer = Depends(current_user)) -> Customer:
    if user.role != Role.CUSTOMER:
        raise PermissionDenied("Customer accounts only.")
    return user


def require_teller(user: Customer = Depends(current_user)) -> Customer:
    if user.role != Role.TELLER:
        raise PermissionDenied("Teller access only.")
    return user


def client_ip(request: Request, trust_proxy_headers: bool) -> str:
    """Caller IP for the signature record. Forwarded headers are honoured only behind a trusted gateway."""
    if trust_proxy_headers:
        fwd = request.headers.get("x-vercel-forwarded-for") or request.headers.get("x-forwarded-for") or ""
        if fwd.strip():
            return fwd.split(",")[0].strip()
    return request.client.host if request.client else ""

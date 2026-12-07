from fastapi import APIRouter, Depends

from ...domain.models import Customer
from ..deps import bearer_token, current_user, get_services
from ..schemas import LoginIn, RegisterIn, customer_out

router = APIRouter(prefix="/api", tags=["auth"])


@router.post("/register")
def register(b: RegisterIn, svc=Depends(get_services)):
    c = svc.auth.register(b.name, b.email, b.password, b.type, b.deposit)
    token, c = svc.auth.login(c.email, b.password)
    return {"token": token, "user": customer_out(c)}


@router.post("/login")
def login(b: LoginIn, svc=Depends(get_services)):
    token, c = svc.auth.login(b.login, b.password)
    return {"token": token, "user": customer_out(c)}


@router.post("/logout")
def logout(token: str = Depends(bearer_token), svc=Depends(get_services)):
    svc.auth.logout(token)
    return {"ok": True}


@router.get("/me")
def me(user: Customer = Depends(current_user)):
    return customer_out(user)

from fastapi import APIRouter, Depends, Request

from ...agent.gateway import ServicesGateway
from ...agent.runtime import BankingAgent
from ...domain.models import Customer
from ...errors import ServiceUnavailable
from ..deps import bearer_token, client_ip, get_services, require_customer
from ..schemas import ChatIn, SignIn, action_out, fraud_out, loan_out

router = APIRouter(prefix="/api", tags=["assistant"])


def get_agent(request: Request, svc=Depends(get_services)) -> BankingAgent:
    """Lazily builds the agent once. Tests/dev can pre-set app.state.agent with any model."""
    state = request.app.state
    if getattr(state, "agent", None) is None:
        import os

        if not os.getenv("ANTHROPIC_API_KEY"):
            raise ServiceUnavailable("The assistant is not configured: set ANTHROPIC_API_KEY on the server.")
        state.agent = BankingAgent.with_anthropic(
            ServicesGateway(svc), svc.settings.agent, svc.audit, svc.checkpointer()
        )
    return state.agent


@router.post("/chat")
def chat(
    b: ChatIn,
    token: str = Depends(bearer_token),
    u: Customer = Depends(require_customer),
    agent: BankingAgent = Depends(get_agent),
    svc=Depends(get_services),
):
    result = agent.run(u.id, svc.auth.conversation_key(token), b.message)
    return {"reply": result.reply, "pending": [action_out(a) for a in svc.approvals.list_pending(u.id)]}


@router.get("/approvals")
def approvals(u: Customer = Depends(require_customer), svc=Depends(get_services)):
    return [action_out(a) for a in svc.approvals.list_pending(u.id)]


@router.post("/approvals/{aid}/approve")
def approve(aid: str, u: Customer = Depends(require_customer), svc=Depends(get_services)):
    t = svc.approvals.approve_transfer(u.id, aid)
    to = t.to_id
    name = next((c.name for c in svc.accounts.directory() if c.id == to), str(to))
    return {
        "txn_id": t.id,
        "amount": t.amount_cents / 100,
        "to_name": name,
        "fraud": fraud_out(svc.fraud.alert_for_txn(t.id)),
    }


@router.post("/approvals/{aid}/reject")
def reject(aid: str, u: Customer = Depends(require_customer), svc=Depends(get_services)):
    svc.approvals.reject(u.id, aid)
    return {"ok": True}


@router.post("/approvals/{aid}/sign")
def sign(aid: str, b: SignIn, request: Request, u: Customer = Depends(require_customer), svc=Depends(get_services)):
    ip = client_ip(request, svc.settings.trust_proxy_headers)
    loan = svc.loans.sign(u.id, aid, b.signed_name, b.agree, b.password, ip)
    return {
        "loan_id": loan.id,
        "principal": loan.principal_cents / 100,
        "monthly": loan.monthly_cents / 100,
        "months": loan.months,
        "signature": loan.signature[:16] + "…",
    }


@router.get("/loans")
def loans(u: Customer = Depends(require_customer), svc=Depends(get_services)):
    return [loan_out(x) for x in svc.loans.list(u.id)]


@router.get("/loan-eligibility")
def eligibility(u: Customer = Depends(require_customer), svc=Depends(get_services)):
    d = svc.loans.eligibility(u.id)
    return {
        "eligible": d.eligible,
        "reason": d.reason,
        "balance": d.balance_cents / 100,
        "min_balance_required": d.min_balance_cents / 100,
        "loan_amount": d.loan_amount_cents / 100,
    }

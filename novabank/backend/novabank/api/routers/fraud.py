from fastapi import APIRouter, Depends, Query

from ...domain.models import Customer, FraudAlertStatus
from ..deps import get_services, require_customer
from ..schemas import alert_out

router = APIRouter(prefix="/api/fraud", tags=["fraud"])


@router.get("/alerts")
def alerts(
    status: FraudAlertStatus | None = Query(None),
    u: Customer = Depends(require_customer),
    svc=Depends(get_services),
):
    """Alerts for the logged-in customer (newest first). `?status=open` for the dashboard banner."""
    return [alert_out(v) for v in svc.fraud.list_alerts(u.id, status)]


@router.post("/alerts/{alert_id}/confirm")
def confirm(alert_id: str, u: Customer = Depends(require_customer), svc=Depends(get_services)):
    """Customer says: 'this transaction was me'."""
    return {"status": svc.fraud.mark_legitimate(u.id, alert_id).status.value}


@router.post("/alerts/{alert_id}/report")
def report(alert_id: str, u: Customer = Depends(require_customer), svc=Depends(get_services)):
    """Customer says: 'this was NOT me' -> opens a fraud ticket for the bank to investigate."""
    issue = svc.fraud.report_fraud(u.id, alert_id)
    return {"status": "reported_fraud", "ticket": issue.id}


@router.post("/rescan")
def rescan(u: Customer = Depends(require_customer), svc=Depends(get_services)):
    """Re-run the deterministic rules over the customer's history (idempotent)."""
    return {"new_alerts": len(svc.fraud.rescan(u.id))}

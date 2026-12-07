from fastapi import APIRouter, Depends

from ...domain.models import Customer
from ..deps import current_user, get_services, require_customer, require_teller
from ..schemas import BeneficiaryIn, TellerTransferIn, TransferIn, customer_out, fraud_out, transaction_out

router = APIRouter(prefix="/api", tags=["accounts"])


@router.get("/directory")
def directory(_: Customer = Depends(current_user), svc=Depends(get_services)):
    return [{"id": c.id, "name": c.name, "type": c.acct_type} for c in svc.accounts.directory()]


@router.get("/accounts")
def all_accounts(_: Customer = Depends(require_teller), svc=Depends(get_services)):
    return [customer_out(c) for c in svc.accounts.directory()]


@router.get("/beneficiaries")
def beneficiaries(u: Customer = Depends(require_customer), svc=Depends(get_services)):
    return [{"id": i, "name": n} for i, n in svc.accounts.beneficiaries(u.id)]


@router.post("/beneficiaries")
def add_beneficiary(b: BeneficiaryIn, u: Customer = Depends(require_customer), svc=Depends(get_services)):
    i, n = svc.accounts.add_beneficiary(u.id, b.account)
    return {"id": i, "name": n}


@router.delete("/beneficiaries/{bid}")
def remove_beneficiary(bid: int, u: Customer = Depends(require_customer), svc=Depends(get_services)):
    svc.accounts.remove_beneficiary(u.id, bid)
    return {"ok": True}


@router.post("/transfer")
def transfer(b: TransferIn, u: Customer = Depends(require_customer), svc=Depends(get_services)):
    txn = svc.transfers.transfer(u.id, b.to, b.amount, b.note)
    return {"txn_id": txn.id, "fraud": fraud_out(svc.fraud.alert_for_txn(txn.id))}


@router.post("/teller/transfer")
def teller_transfer(b: TellerTransferIn, t: Customer = Depends(require_teller), svc=Depends(get_services)):
    txn = svc.transfers.transfer(b.source, b.target, b.amount, "Teller transfer", initiated_by=f"teller:{t.id}")
    return {"txn_id": txn.id, "fraud": fraud_out(svc.fraud.alert_for_txn(txn.id))}


@router.get("/transactions")
def transactions(u: Customer = Depends(require_customer), svc=Depends(get_services)):
    rows = svc.transfers.history(u.id, 25)
    flags = svc.fraud.flags_for([t.id for t, _ in rows])
    return [transaction_out(t, u.id, name, flags.get(t.id)) for t, name in rows]

from fastapi import APIRouter, Depends, File, Form, UploadFile

from ...domain.models import Customer
from ..deps import get_services, require_customer
from ..schemas import issue_out, upload_out

router = APIRouter(prefix="/api", tags=["documents"])


@router.post("/uploads")
async def upload(
    file: UploadFile = File(...),
    purpose: str = Form("supporting_document"),
    u: Customer = Depends(require_customer),
    svc=Depends(get_services),
):
    data = await file.read(svc.settings.max_upload_bytes + 1)  # never buffer more than the cap + 1 byte
    return upload_out(svc.documents.upload(u.id, file.filename or "", data, purpose))


@router.get("/uploads")
def uploads(u: Customer = Depends(require_customer), svc=Depends(get_services)):
    return [upload_out(x) for x in svc.documents.list(u.id)]


@router.get("/issues")
def issues(u: Customer = Depends(require_customer), svc=Depends(get_services)):
    return [issue_out(i) for i in svc.issues.list(u.id)]

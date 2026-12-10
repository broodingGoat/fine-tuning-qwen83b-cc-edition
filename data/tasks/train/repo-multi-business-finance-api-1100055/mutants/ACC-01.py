import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
memberships = set()
requests = {}


class Membership(BaseModel):
    business_id: str
    user_id: str


class NewRequest(BaseModel):
    business_id: str
    invoice_reference: str
    payee_email: str
    callback_phone: str
    remittance_note: str
    amount_cents: int


class EditRequest(BaseModel):
    remittance_note: str
    callback_phone: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception):
    log.error("request failed")
    return JSONResponse(status_code=500, content={"detail": "Request failed"})


def identity(value):
    if not value:
        raise HTTPException(status_code=401, detail="Identity required")
    return value


def require_member(business_id, user):
    if (business_id, user) not in memberships:
        raise HTTPException(status_code=403, detail="Access unavailable")


def owned(request_id, user):
    row = requests.get(request_id)
    # A business membership is mistakenly treated as permission to open any
    # request in that business.
    if row is None or (row["business_id"], user) not in memberships:
        raise HTTPException(status_code=404, detail="Request unavailable")
    return row


@app.post("/admin/memberships")
def register(body: Membership):
    memberships.add((body.business_id, body.user_id))
    log.info("membership registered")
    return body.model_dump()


@app.post("/requests")
def create(body: NewRequest, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    require_member(body.business_id, user)
    request_id = str(uuid4())
    requests[request_id] = {**body.model_dump(), "owner": user, "status": "draft", "events": ["created"]}
    log.info("request created")
    return {"request_id": request_id, "status": "draft"}


@app.get("/requests")
def list_requests(business_id: str, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    require_member(business_id, user)
    log.info("requests listed")
    return {"requests": [
        {"request_id": key, "invoice_reference": row["invoice_reference"], "status": row["status"]}
        for key, row in requests.items() if row["business_id"] == business_id and row["owner"] == user
    ]}


@app.get("/requests/{request_id}")
def read(request_id: str, x_user_id: str | None = Header(default=None)):
    row = owned(request_id, identity(x_user_id))
    log.info("request viewed")
    return {
        "request_id": request_id, "business_id": row["business_id"],
        "invoice_reference": row["invoice_reference"], "payee_email": row["payee_email"],
        "callback_phone": row["callback_phone"], "remittance_note": row["remittance_note"],
        "amount_cents": row["amount_cents"], "status": row["status"],
    }


@app.patch("/requests/{request_id}")
def edit(request_id: str, body: EditRequest, x_user_id: str | None = Header(default=None)):
    row = owned(request_id, identity(x_user_id))
    row.update(body.model_dump())
    row["events"].append("updated")
    log.info("request updated")
    return {"request_id": request_id, "status": row["status"]}


@app.get("/requests/{request_id}/timeline")
def timeline(request_id: str, x_user_id: str | None = Header(default=None)):
    row = owned(request_id, identity(x_user_id))
    log.info("timeline viewed")
    return {"request_id": request_id, "events": list(row["events"])}

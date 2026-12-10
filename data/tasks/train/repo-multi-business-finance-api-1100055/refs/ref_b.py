import logging
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
roster: dict[str, set[str]] = {}
ledger = {}


class Enrollment(BaseModel):
    business_id: str
    user_id: str


class Submission(BaseModel):
    business_id: str
    invoice_reference: str
    payee_email: str
    callback_phone: str
    remittance_note: str
    amount_cents: int


class Revision(BaseModel):
    remittance_note: str
    callback_phone: str


@dataclass
class Entry:
    owner: str
    submission: Submission
    status: str = "draft"
    events: list[str] = field(default_factory=lambda: ["created"])


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


@app.exception_handler(Exception)
async def server_error(request: Request, exc: Exception):
    logger.error("operation failed")
    return JSONResponse({"detail": "Request failed"}, status_code=500)


def caller(header):
    if not header:
        raise HTTPException(401, "Identity required")
    return header


def admitted(business, user):
    if user not in roster.get(business, set()):
        raise HTTPException(403, "Access unavailable")


def entry_for(identifier, header):
    user = caller(header)
    entry = ledger.get(identifier)
    if entry is None or entry.owner != user or user not in roster.get(entry.submission.business_id, set()):
        raise HTTPException(404, "Request unavailable")
    return entry


@app.post("/admin/memberships")
def enroll(data: Enrollment):
    roster.setdefault(data.business_id, set()).add(data.user_id)
    logger.info("membership registered")
    return {"business_id": data.business_id, "user_id": data.user_id}


@app.post("/requests")
def submit(data: Submission, x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    admitted(data.business_id, user)
    identifier = str(uuid4())
    ledger[identifier] = Entry(user, data)
    logger.info("request created")
    return {"request_id": identifier, "status": "draft"}


@app.get("/requests")
def index(business_id: str, x_user_id: str | None = Header(None)):
    user = caller(x_user_id)
    admitted(business_id, user)
    result = []
    for identifier, entry in ledger.items():
        if entry.owner == user and entry.submission.business_id == business_id:
            result.append({
                "request_id": identifier,
                "invoice_reference": entry.submission.invoice_reference,
                "status": entry.status,
            })
    logger.info("requests listed")
    return {"requests": result}


@app.get("/requests/{request_id}")
def details(request_id: str, x_user_id: str | None = Header(None)):
    entry = entry_for(request_id, x_user_id)
    logger.info("request viewed")
    return {"request_id": request_id, **entry.submission.model_dump(), "status": entry.status}


@app.patch("/requests/{request_id}")
def revise(request_id: str, data: Revision, x_user_id: str | None = Header(None)):
    entry = entry_for(request_id, x_user_id)
    entry.submission.remittance_note = data.remittance_note
    entry.submission.callback_phone = data.callback_phone
    entry.events.append("updated")
    logger.info("request updated")
    return {"request_id": request_id, "status": entry.status}


@app.get("/requests/{request_id}/timeline")
def history(request_id: str, x_user_id: str | None = Header(None)):
    entry = entry_for(request_id, x_user_id)
    logger.info("timeline viewed")
    return {"request_id": request_id, "events": entry.events.copy()}

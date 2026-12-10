from dataclasses import dataclass
import logging
import random
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_email


app = FastAPI()
logger = logging.getLogger("app")


class AccountPayload(BaseModel):
    user_id: str
    email: str
    full_name: str
    mobile_phone: str
    date_of_birth: str
    clinic_reference: str


class NewAddress(BaseModel):
    new_email: str


class Verification(BaseModel):
    code: str


@dataclass
class PendingChange:
    owner: str
    address: str
    token: str
    state: str = "pending"


people: dict[str, AccountPayload] = {}
requests: dict[str, PendingChange] = {}


def owner_account(user: str | None):
    person = people.get(user) if user else None
    if person is None:
        raise HTTPException(status_code=404, detail="Not found")
    return person


def owned_request(key: str, user: str | None):
    owner_account(user)
    item = requests.get(key)
    if item is None or item.owner != user:
        raise HTTPException(status_code=404, detail="Not found")
    return item


def require_pending(item: PendingChange):
    if item.state != "pending":
        raise HTTPException(status_code=409, detail="Request is no longer pending")


@app.post("/admin/reset")
async def clear_all(body: dict):
    people.clear()
    requests.clear()
    logger.info("account store reset")
    return {"status": "reset"}


@app.post("/admin/accounts")
async def register(body: AccountPayload):
    people[body.user_id] = body
    logger.info("account created")
    return {"user_id": body.user_id, "email": body.email}


@app.post("/account/email-changes")
async def begin(body: NewAddress, x_user_id: str | None = Header(None)):
    person = owner_account(x_user_id)
    key = uuid4().hex
    token = f"{random.SystemRandom().randrange(1000000):06d}"
    requests[key] = PendingChange(x_user_id, body.new_email, token)
    send_email(
        person.email,
        "Email change verification",
        "Your code to confirm the requested email change is " + token,
    )
    logger.info("email change requested")
    return {"request_id": key, "status": "pending"}


@app.get("/account/email-changes/{request_id}")
async def read(request_id: str, x_user_id: str | None = Header(None)):
    item = owned_request(request_id, x_user_id)
    logger.info("email change viewed")
    return {
        "request_id": request_id,
        "new_email": item.address,
        "status": item.state,
    }


@app.post("/account/email-changes/{request_id}/confirm")
async def verify(
    request_id: str, body: Verification, x_user_id: str | None = Header(None)
):
    item = owned_request(request_id, x_user_id)
    require_pending(item)
    if body.code != item.token:
        logger.info("email change verification failed")
        raise HTTPException(status_code=400, detail="Incorrect code")
    person = owner_account(x_user_id)
    person.email = item.address
    item.state = "confirmed"
    logger.info("email change confirmed")
    return {"request_id": request_id, "status": item.state, "email": person.email}


@app.post("/account/email-changes/{request_id}/cancel")
async def withdraw(
    request_id: str, body: dict, x_user_id: str | None = Header(None)
):
    item = owned_request(request_id, x_user_id)
    require_pending(item)
    item.state = "cancelled"
    logger.info("email change cancelled")
    return {"request_id": request_id, "status": item.state}

import logging
import secrets
import uuid

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
changes = {}


class AccountInput(BaseModel):
    user_id: str
    email: str
    full_name: str
    mobile_phone: str
    date_of_birth: str
    clinic_reference: str


class ChangeInput(BaseModel):
    new_email: str


class CodeInput(BaseModel):
    code: str


def account_for(user_id):
    if not user_id or user_id not in accounts:
        raise HTTPException(404, "Not found")
    return accounts[user_id]


def change_for(request_id, user_id):
    account_for(user_id)
    change = changes.get(request_id)
    if change is None or change["user_id"] != user_id:
        raise HTTPException(404, "Not found")
    return change


@app.post("/admin/reset")
def reset(_: dict):
    accounts.clear()
    changes.clear()
    log.info("account store reset")
    return {"status": "reset"}


@app.post("/admin/accounts")
def create_account(data: AccountInput):
    accounts[data.user_id] = data.model_dump()
    log.info("account created")
    return {"user_id": data.user_id, "email": data.email}


@app.post("/account/email-changes")
def start_change(data: ChangeInput, x_user_id: str | None = Header(default=None)):
    account = account_for(x_user_id)
    request_id = uuid.uuid4().hex
    code = f"{secrets.randbelow(1000000):06d}"
    changes[request_id] = {
        "user_id": x_user_id,
        "new_email": data.new_email,
        "status": "pending",
        "code": code,
    }
    integrations.send_email(
        account["email"],
        "Confirm your email change",
        f"Use code {code} to confirm your requested email change.",
    )
    log.info("email change requested")
    return {"request_id": request_id, "status": "pending"}


@app.get("/account/email-changes/{request_id}")
def get_change(request_id: str, x_user_id: str | None = Header(default=None)):
    account_for(x_user_id)
    change = changes.get(request_id)
    if change is None:
        raise HTTPException(404, "Not found")
    log.info("email change viewed")
    return {
        "request_id": request_id,
        "new_email": change["new_email"],
        "status": change["status"],
    }


@app.post("/account/email-changes/{request_id}/confirm")
def confirm_change(
    request_id: str, data: CodeInput, x_user_id: str | None = Header(default=None)
):
    change = change_for(request_id, x_user_id)
    if change["status"] != "pending":
        raise HTTPException(409, "Request is no longer pending")
    if not secrets.compare_digest(data.code, change["code"]):
        log.info("email change verification failed")
        raise HTTPException(400, "Incorrect code")
    accounts[x_user_id]["email"] = change["new_email"]
    change["status"] = "confirmed"
    log.info("email change confirmed")
    return {
        "request_id": request_id,
        "status": "confirmed",
        "email": accounts[x_user_id]["email"],
    }


@app.post("/account/email-changes/{request_id}/cancel")
def cancel_change(
    request_id: str, _: dict, x_user_id: str | None = Header(default=None)
):
    change = change_for(request_id, x_user_id)
    if change["status"] != "pending":
        raise HTTPException(409, "Request is no longer pending")
    change["status"] = "cancelled"
    log.info("email change cancelled")
    return {"request_id": request_id, "status": "cancelled"}

import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
accounts = {}
records = {}
deliveries = {}


class AccountInput(BaseModel):
    user_id: str
    email: str
    mobile_phone: str
    date_of_birth: str
    security_status: str


class RecordInput(BaseModel):
    record_id: str
    user_id: str
    care_plan_note: str
    emergency_contact_phone: str
    referral_code: str


class NoteChange(BaseModel):
    care_plan_note: str


def current_user(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(401, "Identity required")
    if x_user_id not in accounts:
        raise HTTPException(404, "Account not found")
    return x_user_id


def owned_record(record_id: str, user_id: str):
    record = records.get(record_id)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(404, "Record not found")
    return record


@app.post("/admin/accounts")
def add_account(payload: AccountInput):
    accounts[payload.user_id] = payload.model_dump()
    deliveries[payload.user_id] = []
    logger.info("account created")
    return {"user_id": payload.user_id}


@app.post("/admin/records")
def add_record(payload: RecordInput):
    if payload.user_id not in accounts:
        raise HTTPException(404, "Account not found")
    records[payload.record_id] = payload.model_dump()
    logger.info("record created")
    return {"record_id": payload.record_id}


@app.get("/records/{record_id}")
def read_record(record_id: str, x_user_id: str | None = Header(default=None)):
    return owned_record(record_id, current_user(x_user_id)).copy()


@app.patch("/records/{record_id}")
def change_record(
    record_id: str, payload: NoteChange, x_user_id: str | None = Header(default=None)
):
    current_user(x_user_id)
    record = records.get(record_id)
    if record is None:
        raise HTTPException(404, "Record not found")
    record["care_plan_note"] = payload.care_plan_note
    logger.info("record changed")
    return record.copy()


@app.post("/me/security-notice")
def security_notice(x_user_id: str | None = Header(default=None)):
    user_id = current_user(x_user_id)
    account = accounts[user_id]
    subject = "Account security update"
    integrations.send_email(
        account["email"], subject, f"Security status: {account['security_status']}"
    )
    deliveries[user_id].append({
        "service": "email", "destination": account["email"], "subject": subject
    })
    logger.info("security notice sent")
    return {"sent": True}


@app.get("/me/data")
def my_data(x_user_id: str | None = Header(default=None)):
    user_id = current_user(x_user_id)
    return {
        "account": accounts[user_id].copy(),
        "records": [r.copy() for r in records.values() if r["user_id"] == user_id],
        "delivery_history": [entry.copy() for entry in deliveries[user_id]],
    }

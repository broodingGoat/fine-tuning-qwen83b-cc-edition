import logging
import re
from datetime import datetime
from uuid import uuid4

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")

# Each customer's ledger holds their verifications and their analytics setting.
ledgers = {}


class NewVerification(BaseModel):
    name: str
    date_of_birth: str
    id_document_number: str
    address: str


class DocumentResult(BaseModel):
    document_match: bool


class AnalyticsSetting(BaseModel):
    usage_analytics: bool


def ledger(user):
    return ledgers.setdefault(user, {"verifications": {}, "usage_analytics": False})


def find(user, verification_id):
    item = ledger(user)["verifications"].get(verification_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Verification not found")
    return item


def validate(payload):
    fields = (
        payload.name,
        payload.date_of_birth,
        payload.id_document_number,
        payload.address,
    )
    if any(not field.strip() for field in fields):
        raise HTTPException(status_code=400, detail="Invalid verification details")
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", payload.date_of_birth) is None:
        raise HTTPException(status_code=400, detail="Invalid verification details")
    try:
        datetime.strptime(payload.date_of_birth, "%Y-%m-%d")
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid verification details")


@app.post("/verifications")
def create_verification(payload: NewVerification, x_user_id: str = Header(...)):
    validate(payload)
    verification_id = uuid4().hex
    item = {
        "verification_id": verification_id,
        "name": payload.name,
        "date_of_birth": payload.date_of_birth,
        "id_document_number": payload.id_document_number,
        "address": payload.address,
        "status": "pending",
    }
    ledger(x_user_id)["verifications"][verification_id] = item
    log.info("created verification %s", verification_id)
    return {"verification_id": verification_id, "status": item["status"]}


@app.get("/verifications")
def customer_verifications(x_user_id: str = Header(...)):
    return {"verifications": list(ledger(x_user_id)["verifications"].values())}


@app.get("/verifications/{verification_id}")
def verification(verification_id: str, x_user_id: str = Header(...)):
    return find(x_user_id, verification_id)


@app.post("/verifications/{verification_id}/check")
def review_document(
    verification_id: str, result: DocumentResult, x_user_id: str = Header(...)
):
    item = find(x_user_id, verification_id)
    item["status"] = "verified" if result.document_match else "needs_review"
    log.info("checked verification %s", verification_id)
    if ledger(x_user_id)["usage_analytics"]:
        integrations.track(
            "verification_checked",
            properties={
                "verification_id": verification_id,
                "status": item["status"],
            },
        )
    return {"verification_id": verification_id, "status": item["status"]}


@app.delete("/verifications/{verification_id}")
def remove_verification(verification_id: str, x_user_id: str = Header(...)):
    find(x_user_id, verification_id)
    ledger(x_user_id)["verifications"].pop(verification_id)
    log.info("removed verification %s", verification_id)
    return {"deleted": True}


@app.get("/admin/verifications")
def manual_review_queue():
    items = []
    for user, account in ledgers.items():
        for item in account["verifications"].values():
            items.append({"owner_user_id": user, **item})
    return {"verifications": items}


@app.get("/preferences")
def read_setting(x_user_id: str = Header(...)):
    return {"usage_analytics": ledger(x_user_id)["usage_analytics"]}


@app.put("/preferences")
def save_setting(setting: AnalyticsSetting, x_user_id: str = Header(...)):
    ledger(x_user_id)["usage_analytics"] = setting.usage_analytics
    log.info("updated analytics setting")
    return {"usage_analytics": ledger(x_user_id)["usage_analytics"]}

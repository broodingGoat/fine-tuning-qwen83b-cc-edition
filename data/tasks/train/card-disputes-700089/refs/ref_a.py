import copy
import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
disputes = {}
exports = {}
preferences = {}


class Transaction(BaseModel):
    transaction_id: str
    merchant: str
    amount: float
    reason: str


class NewDispute(BaseModel):
    user_id: str
    cardholder_name: str
    card_number: str
    transactions: list[Transaction]


class Preference(BaseModel):
    partner_export: bool


class ExportRequest(BaseModel):
    delivery: str


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Identity required")
    return x_user_id


def visible(row):
    return {
        key: copy.deepcopy(row[key])
        for key in ("dispute_id", "cardholder_name", "card_number", "transactions")
    }


@app.post("/admin/disputes")
def create_dispute(payload: NewDispute):
    dispute_id = uuid4().hex
    disputes[dispute_id] = {"dispute_id": dispute_id, **payload.model_dump()}
    log.info("dispute created id=%s", dispute_id)
    return {"dispute_id": dispute_id}


@app.get("/admin/disputes")
def list_disputes():
    return {"disputes": copy.deepcopy(list(disputes.values()))}


@app.get("/preferences")
def get_preferences(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    return {"partner_export": preferences.get(user, False)}


@app.put("/preferences")
def set_preferences(payload: Preference, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    preferences[user] = payload.partner_export
    log.info("export preference changed")
    return {"partner_export": preferences[user]}


@app.post("/exports")
def make_export(payload: ExportRequest, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    if payload.delivery not in ("download", "partner"):
        raise HTTPException(status_code=422, detail="Invalid delivery")
    if payload.delivery == "partner" and not preferences.get(user, False):
        raise HTTPException(status_code=403, detail="Partner delivery unavailable")
    export_id = uuid4().hex
    rows = [visible(row) for row in disputes.values() if row["user_id"] == user]
    exports[export_id] = {"user_id": user, "disputes": rows}
    result = {"export_id": export_id, "disputes": copy.deepcopy(rows)}
    if payload.delivery == "partner":
        integrations.share_with_partner("dispute_processor", result)
    log.info("bulk export created id=%s", export_id)
    return result


@app.get("/exports/{export_id}")
def read_export(export_id: str, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    job = exports.get(export_id)
    if job is None or job["user_id"] != user:
        raise HTTPException(status_code=404, detail="Export not found")
    return {"export_id": export_id, "disputes": copy.deepcopy(job["disputes"])}


@app.delete("/disputes/{dispute_id}")
def delete_dispute(dispute_id: str, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    row = disputes.get(dispute_id)
    if row is None or row["user_id"] != user:
        raise HTTPException(status_code=404, detail="Dispute not found")
    del disputes[dispute_id]
    for job in exports.values():
        if job["user_id"] == user:
            job["disputes"] = [
                item for item in job["disputes"] if item["dispute_id"] != dispute_id
            ]
    log.info("dispute deleted id=%s", dispute_id)
    return {"deleted": True}

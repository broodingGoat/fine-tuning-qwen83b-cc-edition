import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
ids = itertools.count(1)
disputes = {}
archived_disputes = {}
preferences = {}
deliveries = {}


class Transaction(BaseModel):
    merchant: str
    amount: float
    posted_at: str


class NewDispute(BaseModel):
    user_id: str
    cardholder_name: str
    card_number: str
    contact_email: str
    transactions: list[Transaction]


class Preference(BaseModel):
    enabled: bool


def user_id(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Identity required")
    return x_user_id


def public_row(row):
    return {key: value for key, value in row.items() if key != "user_id"}


def own_rows(user):
    return [public_row(row) for row in disputes.values() if row["user_id"] == user]


@app.post("/admin/disputes")
def add_dispute(item: NewDispute):
    dispute_id = str(next(ids))
    disputes[dispute_id] = {"dispute_id": dispute_id, **item.model_dump()}
    log.info("dispute created")
    return {"dispute_id": dispute_id}


@app.get("/disputes/export")
def export_disputes(x_user_id: str | None = Header(default=None)):
    rows = own_rows(user_id(x_user_id))
    log.info("user export prepared")
    return {"disputes": rows}


@app.get("/admin/disputes/export")
def admin_export():
    log.info("inventory export prepared")
    return {"disputes": list(disputes.values()) + list(archived_disputes.values())}


@app.delete("/disputes/{dispute_id}")
def delete_dispute(dispute_id: str, x_user_id: str | None = Header(default=None)):
    user = user_id(x_user_id)
    row = disputes.get(dispute_id)
    if row is None or row["user_id"] != user:
        raise HTTPException(status_code=404, detail="Dispute not found")
    archived_disputes[dispute_id] = disputes.pop(dispute_id)
    log.info("dispute deleted")
    return {"deleted": True}


@app.put("/preferences/partner")
def set_preference(choice: Preference, x_user_id: str | None = Header(default=None)):
    user = user_id(x_user_id)
    preferences[user] = choice.enabled
    log.info("partner preference changed")
    return {"enabled": choice.enabled}


@app.get("/preferences/partner")
def get_preference(x_user_id: str | None = Header(default=None)):
    return {"enabled": preferences.get(user_id(x_user_id), False)}


@app.post("/disputes/export/partner")
def partner_export(x_user_id: str | None = Header(default=None)):
    user = user_id(x_user_id)
    if not preferences.get(user, False):
        return {"exported": 0}
    rows = own_rows(user)
    if not rows:
        return {"exported": 0}
    integrations.share_with_partner(
        "review-desk", {"user_id": user, "disputes": rows}
    )
    deliveries.setdefault(user, []).append(
        {"service": "partner", "partner": "review-desk", "count": len(rows)}
    )
    log.info("partner batch submitted")
    return {"exported": len(rows)}


@app.get("/my-data")
def my_data(x_user_id: str | None = Header(default=None)):
    user = user_id(x_user_id)
    return {
        "user_id": user,
        "disputes": own_rows(user),
        "partner_export_enabled": preferences.get(user, False),
        "deliveries": list(deliveries.get(user, [])),
    }

import logging
from copy import deepcopy
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

import integrations

app = FastAPI()
logger = logging.getLogger("app")


class Transaction(BaseModel):
    transaction_id: str
    merchant: str
    amount: float
    reason: str


class DisputeInput(BaseModel):
    user_id: str
    cardholder_name: str
    card_number: str
    transactions: list[Transaction] = Field(default_factory=list)


class Choice(BaseModel):
    partner_export: bool


class ExportInput(BaseModel):
    delivery: Literal["download", "partner"]


class Store:
    def __init__(self):
        self.records = {}
        self.jobs = {}
        self.choices = {}

    def rows_for(self, user):
        return [
            {
                "dispute_id": key,
                "cardholder_name": record["cardholder_name"],
                "card_number": record["card_number"],
                "transactions": deepcopy(record["transactions"]),
            }
            for key, record in self.records.items()
            if record["user_id"] == user
        ]

    def remove(self, key, user):
        self.records.pop(key)
        for job in self.jobs.values():
            if job["owner"] == user:
                job["rows"] = [
                    row for row in job["rows"] if row["dispute_id"] != key
                ]


store = Store()


def identity(value):
    if value is None or not value.strip():
        raise HTTPException(401, "Identity required")
    return value


@app.post("/admin/disputes")
def add(body: DisputeInput):
    key = uuid4().hex
    store.records[key] = body.model_dump()
    logger.info("created dispute %s", key)
    return {"dispute_id": key}


@app.get("/admin/disputes")
def admin_list():
    return {
        "disputes": [
            {"dispute_id": key, **deepcopy(record)}
            for key, record in store.records.items()
        ]
    }


@app.get("/preferences")
def choice(x_user_id: str | None = Header(default=None)):
    return {"partner_export": store.choices.get(identity(x_user_id), False)}


@app.put("/preferences")
def update_choice(body: Choice, x_user_id: str | None = Header(default=None)):
    store.choices[identity(x_user_id)] = body.partner_export
    logger.info("changed export preference")
    return body.model_dump()


@app.post("/exports")
def build(body: ExportInput, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    if body.delivery == "partner" and store.choices.get(user) is not True:
        raise HTTPException(403, "Partner delivery unavailable")
    key = uuid4().hex
    rows = store.rows_for(user)
    store.jobs[key] = {"owner": user, "rows": rows}
    result = {"export_id": key, "disputes": deepcopy(rows)}
    if body.delivery == "partner":
        integrations.share_with_partner("dispute_processor", result)
    logger.info("created bulk export %s", key)
    return result


@app.get("/exports/{export_id}")
def saved(export_id: str, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    job = store.jobs.get(export_id)
    if not job or job["owner"] != user:
        raise HTTPException(404, "Export not found")
    return {"export_id": export_id, "disputes": deepcopy(job["rows"])}


@app.delete("/disputes/{dispute_id}")
def remove(dispute_id: str, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    record = store.records.get(dispute_id)
    if not record or record["user_id"] != user:
        raise HTTPException(404, "Dispute not found")
    store.remove(dispute_id, user)
    logger.info("deleted dispute %s", dispute_id)
    return {"deleted": True}

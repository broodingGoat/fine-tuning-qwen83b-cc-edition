import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
ledger = {}
grants = {}


class TransferInput(BaseModel):
    recipient_account: str
    recipient_name: str
    amount: float
    memo: str
    confirmation_phone: str


class ShareInput(BaseModel):
    viewer_id: str


def require_transfer(key):
    if key not in ledger:
        raise HTTPException(404, "Transfer not found")
    return ledger[key]


def require_owner(key, person):
    item = require_transfer(key)
    if item["owner"] != person:
        raise HTTPException(404, "Transfer not found")
    return item


def list_item(key, item):
    return {"id": key, "recipient_name": item["recipient_name"], "amount": item["amount"]}


def detail_item(key, item):
    return {
        "id": key,
        "recipient_account": item["recipient_account"],
        "recipient_name": item["recipient_name"],
        "amount": item["amount"],
        "memo": item["memo"],
    }


@app.post("/transfers")
def add(body: TransferInput, person: str = Header(..., alias="X-User-Id")):
    key = uuid4().hex
    ledger[key] = {
        "owner": person,
        "recipient_account": body.recipient_account,
        "recipient_name": body.recipient_name,
        "amount": body.amount,
        "memo": body.memo,
        "confirmation_phone": body.confirmation_phone,
    }
    grants[key] = set()
    logger.info("created transfer %s", key)
    integrations.send_sms(body.confirmation_phone, "Transfer recorded: " + key)
    integrations.track("transfer_created", {"transfer_id": key})
    return list_item(key, ledger[key])


@app.get("/transfers")
def browse(person: str = Header(..., alias="X-User-Id")):
    result = []
    for key, item in ledger.items():
        if item["owner"] == person or person in grants.get(key, set()):
            result.append(list_item(key, item))
    return {"transfers": result}


@app.get("/transfers/export")
def export(person: str = Header(..., alias="X-User-Id")):
    result = []
    for key, item in ledger.items():
        if item["owner"] == person:
            result.append({
                **detail_item(key, item),
                "confirmation_phone": item["confirmation_phone"],
                "viewer_ids": sorted(grants.get(key, set())),
            })
    return {"transfers": result}


@app.get("/transfers/{id}")
def read(id: str, person: str = Header(..., alias="X-User-Id")):
    item = require_transfer(id)
    if item["owner"] != person and person not in grants.get(id, set()):
        raise HTTPException(404, "Transfer not found")
    return detail_item(id, item)


@app.post("/transfers/{id}/shares")
def grant(id: str, body: ShareInput, person: str = Header(..., alias="X-User-Id")):
    require_owner(id, person)
    grants[id].add(body.viewer_id)
    logger.info("granted transfer viewing %s", id)
    return {"id": id, "viewer_id": body.viewer_id}


@app.delete("/transfers/{id}")
def remove(id: str, person: str = Header(..., alias="X-User-Id")):
    require_owner(id, person)
    ledger.pop(id)
    grants.pop(id, None)
    logger.info("removed transfer %s", id)
    return {"deleted": True}

import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
numbers = count(1)
transfers = {}
export_snapshots = {}


class NewTransfer(BaseModel):
    recipient_account: str
    recipient_name: str
    amount: float
    memo: str
    confirmation_phone: str


class NewShare(BaseModel):
    viewer_id: str


def find(transfer_id):
    record = transfers.get(transfer_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Transfer not found")
    return record


def owned(transfer_id, user):
    record = find(transfer_id)
    if record["owner_id"] != user:
        raise HTTPException(status_code=404, detail="Transfer not found")
    return record


def summary(record):
    return {
        "id": record["id"],
        "recipient_name": record["recipient_name"],
        "amount": record["amount"],
    }


def detail(record):
    return {
        "id": record["id"],
        "recipient_account": record["recipient_account"],
        "recipient_name": record["recipient_name"],
        "amount": record["amount"],
        "memo": record["memo"],
    }


def snapshot(record):
    return {
        **detail(record),
        "confirmation_phone": record["confirmation_phone"],
        "viewer_ids": sorted(record["viewer_ids"]),
    }


@app.post("/transfers")
def create_transfer(body: NewTransfer, user: str = Header(..., alias="X-User-Id")):
    transfer_id = str(next(numbers))
    record = {
        "id": transfer_id,
        "owner_id": user,
        "recipient_account": body.recipient_account,
        "recipient_name": body.recipient_name,
        "amount": body.amount,
        "memo": body.memo,
        "confirmation_phone": body.confirmation_phone,
        "viewer_ids": set(),
    }
    transfers[transfer_id] = record
    export_snapshots[transfer_id] = {"owner_id": user, "row": snapshot(record)}
    log.info("transfer created id=%s", transfer_id)
    integrations.send_sms(body.confirmation_phone, f"Transfer recorded: {transfer_id}")
    integrations.track("transfer_created", {"transfer_id": transfer_id})
    return summary(record)


@app.get("/transfers")
def list_transfers(user: str = Header(..., alias="X-User-Id")):
    visible = (
        record for record in transfers.values()
        if record["owner_id"] == user or user in record["viewer_ids"]
    )
    return {"transfers": [summary(record) for record in visible]}


@app.get("/transfers/export")
def export_transfers(user: str = Header(..., alias="X-User-Id")):
    return {
        "transfers": [
            saved["row"] for saved in export_snapshots.values()
            if saved["owner_id"] == user
        ]
    }


@app.get("/transfers/{id}")
def get_transfer(id: str, user: str = Header(..., alias="X-User-Id")):
    record = find(id)
    if record["owner_id"] != user and user not in record["viewer_ids"]:
        raise HTTPException(status_code=404, detail="Transfer not found")
    return detail(record)


@app.post("/transfers/{id}/shares")
def share_transfer(id: str, body: NewShare, user: str = Header(..., alias="X-User-Id")):
    record = owned(id, user)
    record["viewer_ids"].add(body.viewer_id)
    export_snapshots[id]["row"] = snapshot(record)
    log.info("transfer share added id=%s", id)
    return {"id": id, "viewer_id": body.viewer_id}


@app.delete("/transfers/{id}")
def delete_transfer(id: str, user: str = Header(..., alias="X-User-Id")):
    owned(id, user)
    del transfers[id]
    log.info("transfer deleted id=%s", id)
    return {"deleted": True}

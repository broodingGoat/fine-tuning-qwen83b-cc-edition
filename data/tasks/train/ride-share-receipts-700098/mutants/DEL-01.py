import logging
from datetime import date, timedelta

import integrations
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
receipts = {}
deliveries = []
next_id = 1


class NewReceipt(BaseModel):
    rider_name: str
    pickup: str
    dropoff: str
    email: str
    created_on: date


class SendRequest(BaseModel):
    sent_on: date


class RetentionRequest(BaseModel):
    today: date


def identity(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Sign in required")
    return x_user_id


def owned(receipt_id: int, user: str):
    receipt = receipts.get(receipt_id)
    if receipt is None or receipt["owner"] != user or receipt["archived"]:
        raise HTTPException(status_code=404, detail="Receipt not found")
    return receipt


def public(receipt):
    return {field: receipt[field] for field in (
        "id", "rider_name", "pickup", "dropoff", "email", "created_on"
    )}


def remove(receipt_id):
    # Archive for the active-receipt screens, retaining the original row and dispatches.
    receipts[receipt_id]["archived"] = True


@app.post("/receipts")
def create_receipt(body: NewReceipt, x_user_id: str | None = Header(default=None)):
    global next_id
    user = identity(x_user_id)
    receipt_id = next_id
    next_id += 1
    receipts[receipt_id] = {
        "id": receipt_id,
        "owner": user,
        "rider_name": body.rider_name,
        "pickup": body.pickup,
        "dropoff": body.dropoff,
        "email": body.email,
        "created_on": body.created_on.isoformat(),
        "archived": False,
    }
    log.info("receipt_created id=%s", receipt_id)
    return {"id": receipt_id}


@app.get("/receipts/{receipt_id}")
def get_receipt(receipt_id: int, x_user_id: str | None = Header(default=None)):
    return public(owned(receipt_id, identity(x_user_id)))


@app.post("/receipts/{receipt_id}/send")
def send_receipt(
    receipt_id: int, body: SendRequest, x_user_id: str | None = Header(default=None)
):
    receipt = owned(receipt_id, identity(x_user_id))
    integrations.send_email(
        receipt["email"],
        "Trip receipt",
        f'{receipt["rider_name"]}: {receipt["pickup"]} to {receipt["dropoff"]}',
    )
    deliveries.append({
        "owner": receipt["owner"],
        "receipt_id": receipt_id,
        "service": "email",
        "destination": receipt["email"],
        "sent_on": body.sent_on.isoformat(),
    })
    log.info("receipt_sent id=%s", receipt_id)
    return {"id": receipt_id, "sent": True}


@app.get("/me/data")
def my_data(x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    return {
        "receipts": [
            public(receipt) for receipt in receipts.values()
            if receipt["owner"] == user
        ],
        "deliveries": [
            {key: delivery[key] for key in (
                "receipt_id", "service", "destination", "sent_on"
            )}
            for delivery in deliveries if delivery["owner"] == user
        ],
    }


@app.delete("/receipts/{receipt_id}")
def delete_receipt(receipt_id: int, x_user_id: str | None = Header(default=None)):
    owned(receipt_id, identity(x_user_id))
    remove(receipt_id)
    log.info("receipt_deleted id=%s", receipt_id)
    return {"deleted": True}


@app.post("/admin/retention/run")
def run_retention(body: RetentionRequest):
    cutoff = body.today - timedelta(days=30)
    expired = [
        receipt_id for receipt_id, receipt in receipts.items()
        if not receipt["archived"]
        and date.fromisoformat(receipt["created_on"]) < cutoff
    ]
    for receipt_id in expired:
        remove(receipt_id)
    log.info("retention_completed removed_count=%s", len(expired))
    return {"removed_count": len(expired)}

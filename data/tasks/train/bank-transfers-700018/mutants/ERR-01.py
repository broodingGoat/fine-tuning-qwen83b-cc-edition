import logging
from decimal import Decimal, InvalidOperation

from fastapi import FastAPI, Header, HTTPException

import integrations

app = FastAPI()
logger = logging.getLogger("app")
transfers = {}
deliveries = {}
next_id = 1


def checked_amount(value, body):
    try:
        if isinstance(value, bool):
            raise ValueError()
        amount = Decimal(str(value))
        if not amount.is_finite() or amount <= 0:
            raise ValueError()
    except (InvalidOperation, ValueError, TypeError):
        raise HTTPException(status_code=400, detail=f"Invalid transfer: {body}")
    return float(amount)


def owned(transfer_id, user_id):
    row = transfers.get(transfer_id)
    if row is None or row["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Transfer not found")
    return row


def public(row):
    return {key: row[key] for key in (
        "transfer_id", "destination_account", "recipient_name",
        "amount", "receipt_phone", "status"
    )}


@app.post("/transfers")
def post_transfer(body: dict, x_user_id: str = Header()):
    global next_id
    fields = ("destination_account", "recipient_name", "receipt_phone")
    if any(not isinstance(body.get(key), str) or not body[key].strip()
           for key in fields):
        raise HTTPException(status_code=400, detail="Invalid transfer")
    amount = checked_amount(body.get("amount"), body)
    transfer_id = next_id
    next_id += 1
    row = {
        "transfer_id": transfer_id,
        "owner": x_user_id,
        "destination_account": body["destination_account"],
        "recipient_name": body["recipient_name"],
        "amount": amount,
        "receipt_phone": body["receipt_phone"],
        "status": "posted",
    }
    transfers[transfer_id] = row
    integrations.send_sms(body["receipt_phone"], f"Transfer posted: reference {transfer_id}")
    deliveries[transfer_id] = {
        "transfer_id": transfer_id,
        "service": "sms",
        "destination": body["receipt_phone"],
        "purpose": "transfer receipt",
    }
    logger.info("transfer posted id=%s", transfer_id)
    return {"transfer_id": transfer_id, "status": "posted"}


@app.get("/transfers/{transfer_id}")
def get_transfer(transfer_id: int, x_user_id: str = Header()):
    return public(owned(transfer_id, x_user_id))


@app.delete("/transfers/{transfer_id}")
def delete_transfer(transfer_id: int, x_user_id: str = Header()):
    owned(transfer_id, x_user_id)
    del transfers[transfer_id]
    deliveries.pop(transfer_id, None)
    logger.info("transfer deleted id=%s", transfer_id)
    return {"deleted": True}


@app.get("/my-data")
def my_data(x_user_id: str = Header()):
    rows = [row for row in transfers.values() if row["owner"] == x_user_id]
    return {
        "transfers": [public(row) for row in rows],
        "deliveries": [deliveries[row["transfer_id"]].copy() for row in rows
                       if row["transfer_id"] in deliveries],
    }

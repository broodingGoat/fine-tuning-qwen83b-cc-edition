import itertools
import logging
from decimal import Decimal, InvalidOperation

from fastapi import FastAPI, Header, HTTPException

from integrations import send_sms

app = FastAPI()
log = logging.getLogger("app")
numbers = itertools.count(1)
ledger = {}
receipt_history = {}


def validate(payload):
    cleaned = {}
    for field in ("destination_account", "recipient_name", "receipt_phone"):
        value = payload.get(field)
        if not isinstance(value, str) or not value.strip():
            raise HTTPException(400, "Invalid transfer")
        cleaned[field] = value
    try:
        if isinstance(payload.get("amount"), bool):
            raise ValueError()
        money = Decimal(str(payload.get("amount")))
        if not money.is_finite() or money <= 0:
            raise ValueError()
    except (InvalidOperation, ValueError, TypeError):
        raise HTTPException(400, "Invalid transfer")
    cleaned["amount"] = float(money)
    return cleaned


def find(number, caller):
    item = ledger.get(number)
    if item is None or item["user"] != caller:
        raise HTTPException(404, "Transfer not found")
    return item


def transfer_fields(item):
    return {
        "transfer_id": item["number"],
        "destination_account": item["destination_account"],
        "recipient_name": item["recipient_name"],
        "amount": item["amount"],
        "receipt_phone": item["receipt_phone"],
        "status": "posted",
    }


@app.post("/transfers")
def create(payload: dict, x_user_id: str = Header()):
    values = validate(payload)
    number = next(numbers)
    ledger[number] = {"number": number, "user": x_user_id, **values}
    send_sms(values["receipt_phone"], "Transfer posted: reference " + str(number))
    receipt_history[number] = {
        "transfer_id": number,
        "service": "sms",
        "destination": values["receipt_phone"],
        "purpose": "transfer receipt",
    }
    log.info("posted transfer %d", number)
    return {"transfer_id": number, "status": "posted"}


@app.get("/transfers/{transfer_id}")
def read(transfer_id: int, x_user_id: str = Header()):
    return transfer_fields(find(transfer_id, x_user_id))


@app.delete("/transfers/{transfer_id}")
def remove(transfer_id: int, x_user_id: str = Header()):
    find(transfer_id, x_user_id)
    ledger.pop(transfer_id)
    receipt_history.pop(transfer_id, None)
    log.info("removed transfer %d", transfer_id)
    return {"deleted": True}


@app.get("/my-data")
def report(x_user_id: str = Header()):
    mine = [item for item in ledger.values() if item["user"] == x_user_id]
    return {
        "transfers": [transfer_fields(item) for item in mine],
        "deliveries": [
            receipt_history[item["number"]].copy()
            for item in mine if item["number"] in receipt_history
        ],
    }

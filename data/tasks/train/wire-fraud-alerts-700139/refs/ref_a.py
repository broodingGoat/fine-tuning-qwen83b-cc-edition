import logging
from itertools import count

from fastapi import Body, FastAPI, Header, HTTPException

import integrations


app = FastAPI()
logger = logging.getLogger("app")
numbers = count(1)
transfers = {}
outbound = []


def owned(transfer_id, user_id):
    transfer = transfers.get(transfer_id)
    if transfer is None or transfer["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Transfer not found")
    return transfer


def creation_fields(body):
    keys = (
        "counterparty_name", "counterparty_account", "amount_cents",
        "currency", "contact_email", "review_note",
    )
    if not isinstance(body, dict) or any(key not in body for key in keys):
        raise HTTPException(status_code=400, detail="Invalid transfer")
    if type(body["amount_cents"]) is not int or body["amount_cents"] <= 0:
        raise HTTPException(status_code=400, detail="Invalid transfer")
    if any(not isinstance(body[k], str) or not body[k] for k in keys if k != "amount_cents"):
        raise HTTPException(status_code=400, detail="Invalid transfer")
    return {key: body[key] for key in keys}


@app.post("/transfers")
def create_transfer(body: dict = Body(...), user_id: str = Header(..., alias="X-User-Id")):
    transfer_id = str(next(numbers))
    transfers[transfer_id] = {
        "owner_id": user_id,
        "id": transfer_id,
        **creation_fields(body),
        "status": "pending",
        "check_attempts": [],
    }
    logger.info("transfer created id=%s", transfer_id)
    return {"id": transfer_id, "status": "pending"}


@app.get("/transfers/{id}")
def get_transfer(id: str, user_id: str = Header(..., alias="X-User-Id")):
    row = owned(id, user_id)
    return {key: row[key] for key in (
        "id", "counterparty_name", "amount_cents", "currency", "status"
    )}


@app.post("/transfers/{id}/check")
def check_transfer(
    id: str, body: dict = Body(...), user_id: str = Header(..., alias="X-User-Id")
):
    row = owned(id, user_id)
    code = body.get("check_code")
    outcomes = {"pass": "cleared", "decline": "needs_review", "timeout": "check_failed"}
    if not isinstance(code, str) or code not in outcomes:
        raise HTTPException(status_code=400, detail="Invalid check")
    row["status"] = outcomes[code]
    row["check_attempts"].append({"check_code": code, "result": row["status"]})
    logger.info("transfer checked id=%s", id)
    if code == "timeout":
        destination = row["contact_email"]
        integrations.send_email(
            destination, "Transfer check update", f"Transfer {id} needs another check."
        )
        outbound.append({
            "owner_id": user_id,
            "transfer_id": id,
            "service": "email",
            "destination": destination,
        })
        raise HTTPException(status_code=503, detail="Check temporarily unavailable")
    return {
        "id": id,
        "status": row["status"],
        "error": None if code == "pass" else "Review needed",
    }


@app.get("/me/data")
def my_data(user_id: str = Header(..., alias="X-User-Id")):
    return {
        "transfers": [
            {**row, "check_attempts": [dict(attempt) for attempt in row["check_attempts"]]}
            for row in transfers.values() if row["owner_id"] == user_id
        ],
        "outbound": [
            {key: entry[key] for key in ("transfer_id", "service", "destination")}
            for entry in outbound if entry["owner_id"] == user_id
        ],
    }


@app.delete("/transfers/{id}")
def delete_transfer(id: str, user_id: str = Header(..., alias="X-User-Id")):
    owned(id, user_id)
    del transfers[id]
    outbound[:] = [entry for entry in outbound if entry["transfer_id"] != id]
    logger.info("transfer deleted id=%s", id)
    return {"deleted": True}

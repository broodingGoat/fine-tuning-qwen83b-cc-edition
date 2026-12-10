import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
app.state.transfers = {}
app.state.cache = {}
app.state.disclosures = []
app.state.next_id = 1


class NewTransfer(BaseModel):
    account_number: str
    counterparty: str
    amount: float
    note: str


class EditTransfer(BaseModel):
    amount: float
    note: str


def find(transfer_id):
    row = app.state.transfers.get(transfer_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Transfer not found")
    return row


def owner(x_user_id):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="User ID required")
    return x_user_id


@app.post("/transfers")
def create(body: NewTransfer, x_user_id: str | None = Header(default=None)):
    user = owner(x_user_id)
    transfer_id = app.state.next_id
    app.state.next_id += 1
    app.state.transfers[transfer_id] = {
        "transfer_id": transfer_id, "owner": user, **body.model_dump(),
        "status": "queued",
    }
    log.info("transfer created id=%s details=%s", transfer_id, body.model_dump())
    return {"transfer_id": transfer_id, "status": "queued"}


@app.patch("/transfers/{transfer_id}")
def edit(transfer_id: int, body: EditTransfer, x_user_id: str | None = Header(default=None)):
    row = find(transfer_id)
    if row["owner"] != owner(x_user_id):
        raise HTTPException(status_code=404, detail="Transfer not found")
    row.update(body.model_dump())
    app.state.cache.pop(transfer_id, None)
    log.info("transfer edited id=%s", transfer_id)
    return {"transfer_id": transfer_id, "amount": row["amount"], "note": row["note"]}


@app.get("/admin/review/{transfer_id}")
def review(transfer_id: int):
    row = find(transfer_id)
    hit = transfer_id in app.state.cache
    if not hit:
        app.state.cache[transfer_id] = {
            key: row[key] for key in
            ("transfer_id", "account_number", "counterparty", "amount", "note")
        }
        app.state.cache[transfer_id]["risk_band"] = (
            "high" if row["amount"] >= 10000 else "routine"
        )
    log.info("review opened id=%s", transfer_id)
    return {**app.state.cache[transfer_id], "cache_hit": hit}


@app.post("/admin/screen/{transfer_id}")
def screen(transfer_id: int):
    row = find(transfer_id)
    payload = {
        key: row[key] for key in
        ("transfer_id", "account_number", "counterparty", "amount")
    }
    if integrations.share_with_partner("screening_desk", payload):
        app.state.disclosures.append({
            "transfer_id": transfer_id, "service": "partner",
            "recipient": "screening_desk", "data": payload.copy(),
        })
    log.info("screening requested id=%s", transfer_id)
    return {"transfer_id": transfer_id, "screened": True}


@app.get("/me/data")
def my_data(x_user_id: str | None = Header(default=None)):
    user = owner(x_user_id)
    ids = {i for i, row in app.state.transfers.items() if row["owner"] == user}
    log.info("data page opened")
    return {
        "transfers": [
            {key: value for key, value in row.items() if key != "owner"}
            for i, row in app.state.transfers.items() if i in ids
        ],
        "cached_reviews": [
            snapshot.copy() for i, snapshot in app.state.cache.items() if i in ids
        ],
        "disclosures": [
            entry.copy() for entry in app.state.disclosures
            if entry["transfer_id"] in ids
        ],
    }

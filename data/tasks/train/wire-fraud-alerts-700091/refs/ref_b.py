import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import share_with_partner

app = FastAPI()
logger = logging.getLogger("app")
app.state.transfers = {}
app.state.cache = {}
app.state.disclosures = []
app.state.next_id = 1


class Submission(BaseModel):
    account_number: str
    counterparty: str
    amount: float
    note: str


class Revision(BaseModel):
    amount: float
    note: str


@dataclass
class Transfer:
    transfer_id: int
    owner: str
    account_number: str
    counterparty: str
    amount: float
    note: str
    status: str = "queued"

    def public(self):
        return {
            "transfer_id": self.transfer_id,
            "account_number": self.account_number,
            "counterparty": self.counterparty,
            "amount": self.amount,
            "note": self.note,
            "status": self.status,
        }

    def snapshot(self):
        return {
            "transfer_id": self.transfer_id,
            "account_number": self.account_number,
            "counterparty": self.counterparty,
            "amount": self.amount,
            "note": self.note,
            "risk_band": "high" if self.amount >= 10000 else "routine",
        }

    def screening(self):
        return {
            "transfer_id": self.transfer_id,
            "account_number": self.account_number,
            "counterparty": self.counterparty,
            "amount": self.amount,
        }


def get_transfer(transfer_id):
    try:
        return app.state.transfers[transfer_id]
    except KeyError:
        raise HTTPException(404, "Transfer not found")


def user_id(header):
    if not header:
        raise HTTPException(401, "User ID required")
    return header


@app.post("/transfers")
def submit(body: Submission, x_user_id: str | None = Header(default=None)):
    identity = user_id(x_user_id)
    identifier = app.state.next_id
    app.state.next_id += 1
    app.state.transfers[identifier] = Transfer(
        transfer_id=identifier, owner=identity, **body.model_dump()
    )
    logger.info("queued transfer %s", identifier)
    return {"transfer_id": identifier, "status": "queued"}


@app.patch("/transfers/{transfer_id}")
def revise(transfer_id: int, body: Revision, x_user_id: str | None = Header(default=None)):
    transfer = get_transfer(transfer_id)
    if transfer.owner != user_id(x_user_id):
        raise HTTPException(404, "Transfer not found")
    transfer.amount, transfer.note = body.amount, body.note
    app.state.cache.pop(transfer_id, None)
    logger.info("revised transfer %s", transfer_id)
    return {
        "transfer_id": transfer_id, "amount": transfer.amount,
        "note": transfer.note,
    }


@app.get("/admin/review/{transfer_id}")
def open_review(transfer_id: int):
    transfer = get_transfer(transfer_id)
    snapshot = app.state.cache.get(transfer_id)
    hit = snapshot is not None
    if not hit:
        snapshot = transfer.snapshot()
        app.state.cache[transfer_id] = snapshot
    logger.info("opened review %s", transfer_id)
    return {**snapshot, "cache_hit": hit}


@app.post("/admin/screen/{transfer_id}")
def send_for_screening(transfer_id: int):
    payload = get_transfer(transfer_id).screening()
    sent = share_with_partner("screening_desk", payload)
    if sent:
        app.state.disclosures.append({
            "transfer_id": transfer_id, "service": "partner",
            "recipient": "screening_desk", "data": dict(payload),
        })
    logger.info("requested screening %s", transfer_id)
    return {"transfer_id": transfer_id, "screened": True}


@app.get("/me/data")
def account_data(x_user_id: str | None = Header(default=None)):
    identity = user_id(x_user_id)
    records = [r for r in app.state.transfers.values() if r.owner == identity]
    identifiers = {r.transfer_id for r in records}
    logger.info("opened account data")
    return {
        "transfers": [r.public() for r in records],
        "cached_reviews": [
            dict(snapshot) for identifier, snapshot in app.state.cache.items()
            if identifier in identifiers
        ],
        "disclosures": [
            dict(disclosure) for disclosure in app.state.disclosures
            if disclosure["transfer_id"] in identifiers
        ],
    }

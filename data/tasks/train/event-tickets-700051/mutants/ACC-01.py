import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
transfers = {}
preferences = {}
disclosures = {}
next_id = 1


class TransferInput(BaseModel):
    buyer_name: str
    buyer_email: str
    seat: str
    recipient_name: str
    recipient_email: str
    reminder_phone: str


class Switch(BaseModel):
    enabled: bool


def caller(x_user_id):
    if not x_user_id:
        raise HTTPException(401, "Authentication required")
    return x_user_id


def owned(transfer_id, user):
    row = transfers.get(transfer_id)
    if row is None or row["owner"] != user:
        raise HTTPException(404, "Transfer not found")
    return row


def summary(row):
    return {"id": row["id"], **row["fields"]}


@app.post("/admin/reset")
def reset():
    global next_id
    transfers.clear()
    preferences.clear()
    disclosures.clear()
    next_id = 1
    log.info("state reset")
    return {"ok": True}


@app.post("/transfers")
def create(body: TransferInput, x_user_id: str | None = Header(default=None)):
    global next_id
    user = caller(x_user_id)
    number = next_id
    next_id += 1
    transfers[number] = {"id": number, "owner": user, "fields": body.model_dump()}
    log.info("transfer created")
    return {"id": number}


@app.get("/transfers/search")
def search(
    buyer_name: str | None = None,
    buyer_email: str | None = None,
    seat: str | None = None,
    x_user_id: str | None = Header(default=None),
):
    user = caller(x_user_id)
    filters = {"buyer_name": buyer_name, "buyer_email": buyer_email, "seat": seat}
    rows = [
        summary(row) for row in transfers.values()
        if row["owner"] == user
        and all(
            value is None or value.casefold() in row["fields"][key].casefold()
            for key, value in filters.items()
        )
    ]
    log.info("transfers searched")
    return {"transfers": rows}


@app.get("/transfers/{transfer_id}")
def detail(transfer_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    row = transfers.get(transfer_id)
    if row is None:
        raise HTTPException(404, "Transfer not found")
    log.info("transfer viewed")
    return summary(row)


@app.get("/preferences/partner-offers")
def get_preference(x_user_id: str | None = Header(default=None)):
    return {"enabled": preferences.get(caller(x_user_id), False)}


@app.put("/preferences/partner-offers")
def set_preference(body: Switch, x_user_id: str | None = Header(default=None)):
    preferences[caller(x_user_id)] = body.enabled
    log.info("partner preference changed")
    return {"enabled": body.enabled}


@app.post("/transfers/{transfer_id}/offer-request")
def offer_request(transfer_id: int, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    row = owned(transfer_id, user)
    if not preferences.get(user, False):
        return {"requested": False}
    fields = row["fields"]
    integrations.share_with_partner(
        "SeatOffers", {"seat": fields["seat"], "recipient_email": fields["recipient_email"]}
    )
    disclosures.setdefault(user, []).append({
        "service": "partner", "partner": "SeatOffers", "transfer_id": transfer_id
    })
    log.info("partner offer requested")
    return {"requested": True}


@app.get("/my-data")
def my_data(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    return {
        "user_id": user,
        "partner_offers": preferences.get(user, False),
        "transfers": [summary(row) for row in transfers.values() if row["owner"] == user],
        "disclosures": list(disclosures.get(user, [])),
    }

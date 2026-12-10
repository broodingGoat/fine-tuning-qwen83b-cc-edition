from collections import defaultdict
from itertools import count
import logging

from fastapi import FastAPI, Header
from pydantic import BaseModel

import integrations


app = FastAPI()
events = logging.getLogger("app")
serial = count(1)
orders_by_user = defaultdict(list)
offers_by_user = {}


class OrderUpload(BaseModel):
    owner_name: str
    vin: str
    phone: str


class Upload(BaseModel):
    rows: list[OrderUpload]


class Switch(BaseModel):
    offers_enabled: bool


class Message(BaseModel):
    text: str


def identity(x_user_id: str = Header()):
    return x_user_id


@app.post("/orders/import")
def upload(payload: Upload, x_user_id: str = Header()):
    added = [
        {
            "order_id": next(serial),
            "owner_name": entry.owner_name,
            "vin": entry.vin,
            "phone": entry.phone,
        }
        for entry in payload.rows
    ]
    orders_by_user[x_user_id].extend(added)
    ids = [entry["order_id"] for entry in added]
    events.info("import event: %d orders", len(ids))
    return {"imported": len(ids), "order_ids": ids}


@app.get("/orders")
def orders(x_user_id: str = Header()):
    return {"orders": [dict(entry) for entry in orders_by_user[x_user_id]]}


@app.get("/offers/preference")
def switch_status(x_user_id: str = Header()):
    return {"offers_enabled": offers_by_user.get(x_user_id, False)}


@app.put("/offers/preference")
def update_switch(payload: Switch, x_user_id: str = Header()):
    offers_by_user[x_user_id] = payload.offers_enabled
    events.info("preference update event")
    return {"offers_enabled": payload.offers_enabled}


@app.post("/offers/send")
def dispatch(payload: Message, x_user_id: str = Header()):
    selected = orders_by_user[x_user_id] if offers_by_user.get(x_user_id, False) else ()
    total = 0
    for entry in selected:
        integrations.send_sms(entry["phone"], payload.text)
        total += 1
    events.info("send event: %d texts", total)
    return {"sent": total}

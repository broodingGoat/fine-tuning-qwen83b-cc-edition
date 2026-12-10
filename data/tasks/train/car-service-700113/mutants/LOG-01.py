import logging

from fastapi import FastAPI, Header
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")

orders = []
preferences = {}
next_order_id = 1


class ImportRow(BaseModel):
    owner_name: str
    vin: str
    phone: str


class ImportRequest(BaseModel):
    rows: list[ImportRow]


class PreferenceRequest(BaseModel):
    offers_enabled: bool


class SendRequest(BaseModel):
    text: str


@app.post("/orders/import")
def import_orders(
    request: ImportRequest, user_id: str = Header(alias="X-User-Id")
):
    global next_order_id
    ids = []
    for row in request.rows:
        order_id = next_order_id
        next_order_id += 1
        orders.append(
            {
                "order_id": order_id,
                "user_id": user_id,
                "owner_name": row.owner_name,
                "vin": row.vin,
                "phone": row.phone,
            }
        )
        ids.append(order_id)
        logger.debug("imported order row=%s", row)
    logger.info("orders import completed count=%d", len(ids))
    return {"imported": len(ids), "order_ids": ids}


@app.get("/orders")
def list_orders(user_id: str = Header(alias="X-User-Id")):
    return {
        "orders": [
            {
                "order_id": order["order_id"],
                "owner_name": order["owner_name"],
                "vin": order["vin"],
                "phone": order["phone"],
            }
            for order in orders
            if order["user_id"] == user_id
        ]
    }


@app.get("/offers/preference")
def get_preference(user_id: str = Header(alias="X-User-Id")):
    return {"offers_enabled": preferences.get(user_id, False)}


@app.put("/offers/preference")
def put_preference(
    request: PreferenceRequest, user_id: str = Header(alias="X-User-Id")
):
    preferences[user_id] = request.offers_enabled
    logger.info("offers preference changed")
    return {"offers_enabled": request.offers_enabled}


@app.post("/offers/send")
def send_offers(request: SendRequest, user_id: str = Header(alias="X-User-Id")):
    sent = 0
    if preferences.get(user_id, False):
        for order in orders:
            if order["user_id"] == user_id:
                integrations.send_sms(order["phone"], request.text)
                sent += 1
    logger.info("offers send completed count=%d", sent)
    return {"sent": sent}

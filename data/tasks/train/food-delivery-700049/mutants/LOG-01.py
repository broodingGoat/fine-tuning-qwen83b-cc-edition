import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
orders = {}
preferences = {}
disclosures = {}
next_id = 1


class ImportOrder(BaseModel):
    external_order_id: str
    name: str
    address: str
    phone: str
    card_last4: str


class ImportBatch(BaseModel):
    orders: list[ImportOrder]


class Preference(BaseModel):
    enabled: bool


def customer(x_user_id):
    if not x_user_id:
        raise HTTPException(401, "Customer header required")
    return x_user_id


def visible_orders(user):
    return [
        {key: value for key, value in row.items() if key != "owner"}
        for row in orders.values()
        if row["owner"] == user
    ]


@app.post("/orders/import")
def import_orders(body: ImportBatch, x_user_id: str | None = Header(default=None)):
    global next_id
    user = customer(x_user_id)
    ids = []
    for item in body.orders:
        order_id = next_id
        next_id += 1
        orders[order_id] = {"id": order_id, "owner": user, **item.model_dump()}
        ids.append(order_id)
    log.debug("import payload: %s", body.model_dump())
    log.info("orders imported: count=%d", len(ids))
    return {"imported": len(ids), "order_ids": ids}


@app.get("/orders")
def list_orders(x_user_id: str | None = Header(default=None)):
    user = customer(x_user_id)
    log.info("orders listed")
    return {"orders": visible_orders(user)}


@app.get("/preferences/offer-sharing")
def get_preference(x_user_id: str | None = Header(default=None)):
    user = customer(x_user_id)
    return {"enabled": preferences.get(user, False)}


@app.put("/preferences/offer-sharing")
def put_preference(body: Preference, x_user_id: str | None = Header(default=None)):
    user = customer(x_user_id)
    preferences[user] = body.enabled
    log.info("offer-sharing preference updated")
    return {"enabled": body.enabled}


@app.post("/orders/{order_id}/offer-share")
def offer_share(order_id: int, x_user_id: str | None = Header(default=None)):
    user = customer(x_user_id)
    row = orders.get(order_id)
    if row is None or row["owner"] != user:
        raise HTTPException(404, "Order not found")
    shared = preferences.get(user, False)
    if shared:
        integrations.share_with_partner(
            "local-offers",
            {"order_id": order_id, "name": row["name"], "address": row["address"]},
        )
        disclosures.setdefault(user, []).append(
            {"service": "partner", "partner": "local-offers", "order_id": order_id}
        )
    log.info("offer handoff evaluated: order=%d shared=%s", order_id, shared)
    return {"order_id": order_id, "shared": shared}


@app.get("/your-data")
def your_data(x_user_id: str | None = Header(default=None)):
    user = customer(x_user_id)
    log.info("customer data viewed")
    return {
        "offer_sharing": preferences.get(user, False),
        "orders": visible_orders(user),
        "disclosures": list(disclosures.get(user, [])),
    }

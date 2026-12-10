import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
orders = {}
order_ids = count(1)


class AccountInput(BaseModel):
    name: str
    address: str
    phone: str
    card_last4: str


class OffersInput(BaseModel):
    offers_enabled: bool


class OrderInput(BaseModel):
    restaurant: str
    meal: str


def account_for(user_id):
    if user_id not in accounts:
        raise HTTPException(status_code=404, detail="Not found")
    return accounts[user_id]


def order_for(user_id, order_id):
    account_for(user_id)
    record = orders.get(order_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return record


def public_order(record):
    return {key: record[key] for key in ("order_id", "restaurant", "meal")}


@app.post("/account")
def create_account(body: AccountInput, user_id: str = Header(..., alias="X-User-Id")):
    if user_id in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    accounts[user_id] = {**body.model_dump(), "offers_enabled": False}
    log.info("account created")
    return accounts[user_id].copy()


@app.get("/account")
def read_account(user_id: str = Header(..., alias="X-User-Id")):
    return account_for(user_id).copy()


@app.get("/account/offers")
def read_offers(user_id: str = Header(..., alias="X-User-Id")):
    return {"offers_enabled": account_for(user_id)["offers_enabled"]}


@app.put("/account/offers")
def update_offers(
    body: OffersInput, user_id: str = Header(..., alias="X-User-Id")
):
    account_for(user_id)["offers_enabled"] = body.offers_enabled
    log.info("offer setting changed")
    return {"offers_enabled": body.offers_enabled}


@app.post("/orders")
def create_order(body: OrderInput, user_id: str = Header(..., alias="X-User-Id")):
    account_for(user_id)
    order_id = next(order_ids)
    record = {"order_id": order_id, **body.model_dump(), "owner": user_id}
    orders[order_id] = record
    log.info("order created")
    return public_order(record)


@app.get("/orders/{order_id}")
def read_order(order_id: int, user_id: str = Header(..., alias="X-User-Id")):
    return public_order(order_for(user_id, order_id))


@app.delete("/orders/{order_id}")
def delete_order(order_id: int, user_id: str = Header(..., alias="X-User-Id")):
    order_for(user_id, order_id)
    del orders[order_id]
    log.info("order deleted")
    return {"deleted": True}


@app.post("/orders/{order_id}/offer")
def request_offer(order_id: int, user_id: str = Header(..., alias="X-User-Id")):
    account_for(user_id)
    # BUG: this path looks up the order without checking its owner.
    record = orders.get(order_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Not found")
    customer = account_for(record["owner"])
    if not customer["offers_enabled"]:
        log.info("offer request skipped")
        return {"sent": False}
    integrations.share_with_partner(
        "restaurant-offers",
        {
            "name": customer["name"],
            "address": customer["address"],
            "restaurant": record["restaurant"],
        },
    )
    log.info("offer requested")
    return {"sent": True}


@app.delete("/account")
def delete_account(user_id: str = Header(..., alias="X-User-Id")):
    account_for(user_id)
    for order_id in [key for key, value in orders.items() if value["owner"] == user_id]:
        del orders[order_id]
    del accounts[user_id]
    log.info("account deleted")
    return {"deleted": True}

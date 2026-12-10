import logging
from collections import defaultdict
from itertools import count

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import share_with_partner


app = FastAPI()
events = logging.getLogger("app")
numbers = count(1)
rows_by_user = defaultdict(list)
choices = {}
handoffs_by_user = defaultdict(list)


class OrderInput(BaseModel):
    external_order_id: str
    name: str
    address: str
    phone: str
    card_last4: str


class Upload(BaseModel):
    orders: list[OrderInput]


class OfferChoice(BaseModel):
    enabled: bool


def caller(x_user_id: str | None = Header(default=None)):
    if x_user_id is None or not x_user_id.strip():
        raise HTTPException(401, "Customer header required")
    return x_user_id


def find_order(owner, number):
    for entry in rows_by_user[owner]:
        if entry["id"] == number:
            return entry
    raise HTTPException(404, "Order not found")


@app.post("/orders/import")
def upload(batch: Upload, owner: str = Depends(caller)):
    new_ids = []
    for source in batch.orders:
        number = next(numbers)
        rows_by_user[owner].append({"id": number, **source.model_dump()})
        new_ids.append(number)
    events.info("import completed: %d orders", len(new_ids))
    return {"imported": len(new_ids), "order_ids": new_ids}


@app.get("/orders")
def orders(owner: str = Depends(caller)):
    events.info("order list requested")
    return {"orders": [dict(entry) for entry in rows_by_user[owner]]}


@app.get("/preferences/offer-sharing")
def read_choice(owner: str = Depends(caller)):
    return {"enabled": choices.get(owner, False)}


@app.put("/preferences/offer-sharing")
def save_choice(body: OfferChoice, owner: str = Depends(caller)):
    choices[owner] = body.enabled
    events.info("offer choice saved")
    return {"enabled": choices[owner]}


@app.post("/orders/{order_id}/offer-share")
def request_offer(order_id: int, owner: str = Depends(caller)):
    order = find_order(owner, order_id)
    allowed = choices.get(owner, False)
    if allowed:
        share_with_partner(
            "local-offers",
            {
                "order_id": order["id"],
                "name": order["name"],
                "address": order["address"],
            },
        )
        handoffs_by_user[owner].append(
            {"service": "partner", "partner": "local-offers", "order_id": order_id}
        )
    events.info("offer request processed for order %d", order_id)
    return {"order_id": order_id, "shared": allowed}


@app.get("/your-data")
def customer_data(owner: str = Depends(caller)):
    events.info("customer data requested")
    return {
        "offer_sharing": choices.get(owner, False),
        "orders": [dict(entry) for entry in rows_by_user[owner]],
        "disclosures": [dict(entry) for entry in handoffs_by_user[owner]],
    }

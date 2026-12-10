import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import integrations


app = FastAPI()
log = logging.getLogger("app")
orders = {}
fees = {}
next_id = 1


class NewOrder(BaseModel):
    name: str
    address: str
    phone: str
    card_last4: str
    item_count: int = Field(ge=1, le=20)
    offer_updates: bool = False


class Preference(BaseModel):
    offer_updates: bool


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def owned(order_id, user_id):
    row = orders.get(order_id)
    if row is None or row["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Order not found")
    return row


@app.post("/admin/reset")
def reset():
    global next_id
    orders.clear()
    fees.clear()
    next_id = 1
    log.info("order state reset")
    return {"ok": True}


@app.post("/admin/cache/clear")
def clear_cache():
    count = len(fees)
    fees.clear()
    log.info("fee cache cleared")
    return {"cleared": count}


@app.post("/orders")
def create_order(payload: NewOrder, x_user_id: str = Header()):
    global next_id
    oid = next_id
    next_id += 1
    orders[oid] = {"owner": x_user_id, **payload.model_dump()}
    log.info("order created")
    return {"order_id": oid}


@app.get("/orders/{order_id}")
def read_order(order_id: int, x_user_id: str = Header()):
    row = owned(order_id, x_user_id)
    log.info("order viewed")
    return {"order_id": order_id, **{key: row[key] for key in NewOrder.model_fields}}


@app.get("/orders/{order_id}/delivery-fee")
def delivery_fee(order_id: int, x_user_id: str = Header()):
    row = owned(order_id, x_user_id)
    count = row["item_count"]
    hit = count in fees
    if not hit:
        fees[count] = 300 + 50 * count
    log.info("delivery fee cache lookup")
    return {"order_id": order_id, "delivery_fee": fees[count], "cache_hit": hit}


@app.get("/orders/{order_id}/offer-preference")
def get_preference(order_id: int, x_user_id: str = Header()):
    row = owned(order_id, x_user_id)
    return {"order_id": order_id, "offer_updates": row["offer_updates"]}


@app.put("/orders/{order_id}/offer-preference")
def set_preference(order_id: int, payload: Preference, x_user_id: str = Header()):
    row = owned(order_id, x_user_id)
    row["offer_updates"] = payload.offer_updates
    log.info("offer preference changed")
    return {"order_id": order_id, "offer_updates": row["offer_updates"]}


@app.post("/orders/{order_id}/offers/preview")
def preview_offer(order_id: int, x_user_id: str = Header()):
    row = owned(order_id, x_user_id)
    sent = row["offer_updates"]
    if sent:
        integrations.share_with_partner(
            "delivery_offers",
            {"order_id": order_id, "name": row["name"], "address": row["address"]},
        )
    log.info("offer preview completed")
    return {"order_id": order_id, "offer_sent": sent}

import itertools
import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

import integrations


app = FastAPI()
logger = logging.getLogger("app")
sequence = itertools.count(1)
order_book = {}
fee_cache = {}


class OrderInput(BaseModel):
    name: str
    address: str
    phone: str
    card_last4: str
    item_count: int = Field(ge=1, le=20)
    offer_updates: bool = False


class ChoiceInput(BaseModel):
    offer_updates: bool


@app.exception_handler(RequestValidationError)
async def handle_validation(request: Request, error: RequestValidationError):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def find_order(number, caller):
    entry = order_book.get(number)
    if not entry or entry["caller"] != caller:
        raise HTTPException(404, "Order not found")
    return entry


def preference_response(number, entry):
    return {"order_id": number, "offer_updates": entry["choice"]}


@app.post("/admin/reset")
def reset():
    global sequence
    order_book.clear()
    fee_cache.clear()
    sequence = itertools.count(1)
    logger.info("reset completed")
    return {"ok": True}


@app.post("/admin/cache/clear")
def clear():
    removed = len(fee_cache)
    fee_cache.clear()
    logger.info("fee entries cleared")
    return {"cleared": removed}


@app.post("/orders")
def add_order(data: OrderInput, x_user_id: str = Header()):
    number = next(sequence)
    fields = data.model_dump()
    choice = fields.pop("offer_updates")
    order_book[number] = {"caller": x_user_id, "fields": fields, "choice": choice}
    logger.info("order added")
    return {"order_id": number}


@app.get("/orders/{order_id}")
def get_order(order_id: int, x_user_id: str = Header()):
    entry = find_order(order_id, x_user_id)
    logger.info("order retrieved")
    return {
        "order_id": order_id,
        **entry["fields"],
        "offer_updates": entry["choice"],
    }


@app.get("/orders/{order_id}/delivery-fee")
def fee(order_id: int, x_user_id: str = Header()):
    entry = find_order(order_id, x_user_id)
    count = entry["fields"]["item_count"]
    cached = count in fee_cache
    amount = fee_cache.setdefault(count, 300 + count * 50)
    logger.info("fee looked up")
    return {"order_id": order_id, "delivery_fee": amount, "cache_hit": cached}


@app.get("/orders/{order_id}/offer-preference")
def choice(order_id: int, x_user_id: str = Header()):
    return preference_response(order_id, find_order(order_id, x_user_id))


@app.put("/orders/{order_id}/offer-preference")
def update_choice(order_id: int, data: ChoiceInput, x_user_id: str = Header()):
    entry = find_order(order_id, x_user_id)
    entry["choice"] = data.offer_updates
    logger.info("offer choice updated")
    return preference_response(order_id, entry)


@app.post("/orders/{order_id}/offers/preview")
def offer(order_id: int, x_user_id: str = Header()):
    entry = find_order(order_id, x_user_id)
    enabled = entry["choice"]
    if enabled:
        fields = entry["fields"]
        integrations.share_with_partner(
            "delivery_offers",
            {
                "order_id": order_id,
                "name": fields["name"],
                "address": fields["address"],
            },
        )
    logger.info("offer preview requested")
    return {"order_id": order_id, "offer_sent": enabled}

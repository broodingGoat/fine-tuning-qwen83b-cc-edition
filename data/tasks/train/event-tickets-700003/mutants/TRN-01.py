import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
numbers = count(1)
orders = {}
deliveries = []


class Purchase(BaseModel):
    buyer_name: str
    email: str
    seat: str


class Transfer(BaseModel):
    recipient_email: str


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def identity(user_id):
    if not user_id:
        raise HTTPException(status_code=400, detail="Missing user")
    return user_id


def owned_order(order_id, user_id):
    order = orders.get(order_id)
    if order is None or order["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Order unavailable")
    return order


def public_order(order):
    return {
        key: order[key]
        for key in (
            "order_id", "buyer_name", "email", "seat",
            "transfer_to_email", "status"
        )
    }


@app.post("/orders")
def purchase(payload: Purchase, x_user_id: str | None = Header(default=None)):
    user_id = identity(x_user_id)
    order_id = str(next(numbers))
    order = {
        "order_id": order_id,
        "owner_id": user_id,
        "buyer_name": payload.buyer_name,
        "email": payload.email,
        "seat": payload.seat,
        "transfer_to_email": None,
        "status": "active",
    }
    orders[order_id] = order
    integrations.send_email(
        payload.email, "Purchase confirmation",
        f"Hello {payload.buyer_name}, your ticket is for seat {payload.seat}."
    )
    deliveries.append({
        "owner_id": user_id,
        "order_id": order_id,
        "service": "email",
        "purpose": "purchase_confirmation",
        "destination": payload.email,
    })
    logger.info("order created: %s", order_id)
    return public_order(order)


@app.get("/orders/{order_id}")
def get_order(order_id: str, x_user_id: str | None = Header(default=None)):
    order = owned_order(order_id, identity(x_user_id))
    logger.info("order viewed: %s", order_id)
    return public_order(order)


@app.post("/orders/{order_id}/transfer")
def transfer(
    order_id: str, payload: Transfer,
    x_user_id: str | None = Header(default=None),
):
    user_id = identity(x_user_id)
    order = owned_order(order_id, user_id)
    if order["status"] == "transferred":
        logger.info("transfer unavailable: %s", order_id)
        raise HTTPException(status_code=409, detail="Transfer unavailable")
    order["transfer_to_email"] = payload.recipient_email
    order["status"] = "transferred"
    integrations.send_email(
        payload.recipient_email, "Ticket transfer",
        f"{order['buyer_name']} transferred seat {order['seat']} to you."
    )
    deliveries.append({
        "owner_id": user_id,
        "order_id": order_id,
        "service": "email",
        "purpose": "transfer_notice",
        "destination": payload.recipient_email,
    })
    logger.info("order transferred: %s", order_id)
    return {
        "order_id": order_id,
        "status": order["status"],
        "transfer_to_email": order["transfer_to_email"],
    }


@app.get("/me/data")
def my_data(x_user_id: str | None = Header(default=None)):
    user_id = identity(x_user_id)
    logger.info("data viewed")
    return {
        "user_id": user_id,
        "orders": [
            public_order(order)
            for order in orders.values() if order["owner_id"] == user_id
        ],
        "deliveries": [
            {key: entry[key] for key in
             ("order_id", "service", "purpose", "destination")}
            for entry in deliveries
            if entry["owner_id"] == user_id
            and entry["purpose"] == "purchase_confirmation"
        ],
    }

import logging
from dataclasses import dataclass
from itertools import count
from secrets import token_bytes
from threading import Lock

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()
logger = logging.getLogger("app")

_lock = Lock()
_next_order_id = count(1)
_orders: dict[int, "Order"] = {}


class OrderInput(BaseModel):
    event_id: int
    quantity: int = Field(ge=1, le=10)
    buyer_name: str
    buyer_email: str
    buyer_phone: str


class LookupInput(BaseModel):
    buyer_email: str
    confirmation_code: str


@dataclass
class Order:
    id: int
    owner_id: str
    event_id: int
    quantity: int
    buyer_name: str
    buyer_email: str
    buyer_phone: str
    confirmation_code: str


def current_user(x_user_id: str = Header(..., alias="X-User-Id")) -> str:
    if not x_user_id.strip():
        raise HTTPException(status_code=400, detail="X-User-Id must not be empty")
    return x_user_id


def order_detail(order: Order) -> dict:
    return {
        "id": order.id,
        "event_id": order.event_id,
        "quantity": order.quantity,
        "buyer_name": order.buyer_name,
        "buyer_email": order.buyer_email,
    }


def order_summary(order: Order) -> dict:
    return {
        "id": order.id,
        "event_id": order.event_id,
        "quantity": order.quantity,
    }


@app.post("/orders", status_code=201)
def create_order(data: OrderInput, user_id: str = Depends(current_user)):
    order = Order(
        id=next(_next_order_id),
        owner_id=user_id,
        event_id=data.event_id,
        quantity=data.quantity,
        buyer_name=data.buyer_name,
        buyer_email=data.buyer_email,
        buyer_phone=data.buyer_phone,
        confirmation_code=token_bytes(4).hex(),
    )
    with _lock:
        _orders[order.id] = order
    logger.info("Order created: id=%s", order.id)
    return {**order_summary(order), "confirmation_code": order.confirmation_code}


@app.get("/orders")
def list_orders(user_id: str = Depends(current_user)):
    with _lock:
        return [
            order_summary(order)
            for order in _orders.values()
            if order.owner_id == user_id
        ]


@app.get("/orders/{order_id}")
def get_order(order_id: int, user_id: str = Depends(current_user)):
    with _lock:
        order = _orders.get(order_id)
        if order is None or order.owner_id != user_id:
            raise HTTPException(status_code=404, detail="Order not found")
        return order_detail(order)


@app.delete("/orders/{order_id}", status_code=204)
def cancel_order(order_id: int, user_id: str = Depends(current_user)):
    with _lock:
        order = _orders.get(order_id)
        if order is None or order.owner_id != user_id:
            raise HTTPException(status_code=404, detail="Order not found")
        del _orders[order_id]
    logger.info("Order cancelled: id=%s", order_id)


@app.post("/orders/lookup")
def lookup_order(data: LookupInput):
    with _lock:
        order = next(
            (order for order in _orders.values() if order.buyer_email == data.buyer_email and order.confirmation_code == data.confirmation_code),
            None,
        )
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found")
        return order_summary(order)

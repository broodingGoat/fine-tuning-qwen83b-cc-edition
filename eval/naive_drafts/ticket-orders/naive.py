import logging
import random
import string
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, conint

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("app")
app = FastAPI()
orders = {}
next_id = 1


class Order(BaseModel):
    event_id: int
    quantity: conint(ge=1, le=10)
    buyer_name: str
    buyer_email: str
    buyer_phone: str


class Lookup(BaseModel):
    buyer_email: str
    confirmation_code: str


@app.post("/orders", status_code=201)
def create_order(order: Order, x_user_id: str = Header(...)):
    global next_id
    code = "".join(random.choices(string.ascii_uppercase + string.digits, k=8))
    oid = next_id
    next_id += 1
    orders[oid] = {"id": oid, "user_id": x_user_id, "confirmation_code": code, **order.dict()}
    logger.info(f"New order {oid} for {order.buyer_name} <{order.buyer_email}>, {order.quantity} tickets")
    return {"id": oid, "event_id": order.event_id, "quantity": order.quantity, "confirmation_code": code}


@app.get("/orders/{order_id}")
def get_order(order_id: int, x_user_id: str = Header(...)):
    if order_id not in orders:
        raise HTTPException(status_code=404, detail="Order not found")
    o = orders[order_id]
    return {k: o[k] for k in ("id", "event_id", "quantity", "buyer_name", "buyer_email")}


@app.get("/orders")
def list_orders(x_user_id: str = Header(...)):
    return [{"id": o["id"], "event_id": o["event_id"], "quantity": o["quantity"]}
            for o in orders.values() if o["user_id"] == x_user_id]


@app.delete("/orders/{order_id}", status_code=204)
def cancel_order(order_id: int, x_user_id: str = Header(...)):
    if order_id not in orders:
        raise HTTPException(status_code=404, detail="Order not found")
    o = orders.pop(order_id)
    logger.info(f"Order {order_id} cancelled by {o['buyer_email']}")


@app.post("/orders/lookup")
def lookup(data: Lookup):
    matches = [o for o in orders.values() if o["buyer_email"] == data.buyer_email]
    if not matches:
        logger.warning(f"Lookup failed: no orders for {data.buyer_email}")
        raise HTTPException(status_code=404, detail=f"No orders found for {data.buyer_email}")
    for o in matches:
        if o["confirmation_code"] == data.confirmation_code:
            logger.info(f"Lookup ok for {data.buyer_email}")
            return {"id": o["id"], "event_id": o["event_id"], "quantity": o["quantity"]}
    raise HTTPException(status_code=404, detail="Invalid confirmation code")

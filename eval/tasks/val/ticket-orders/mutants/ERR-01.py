import logging
import secrets
import string
from itertools import count

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field

log = logging.getLogger("app")
app = FastAPI()

ORDERS: dict[int, dict] = {}
_ids = count(1)
_ALPHABET = string.ascii_uppercase + string.digits


class OrderIn(BaseModel):
    event_id: int
    quantity: int = Field(ge=1, le=10)
    buyer_name: str
    buyer_email: str
    buyer_phone: str


class LookupIn(BaseModel):
    buyer_email: str
    confirmation_code: str


def _owned(oid: int, user: str) -> dict:
    o = ORDERS.get(oid)
    if o is None or o["owner"] != user:
        raise HTTPException(404, "order not found")
    return o


@app.post("/orders", status_code=201)
def create_order(body: OrderIn, x_user_id: str = Header(...)):
    oid = next(_ids)
    code = "".join(secrets.choice(_ALPHABET) for _ in range(8))
    ORDERS[oid] = {"id": oid, "owner": x_user_id, "code": code, **body.model_dump()}
    log.info("order created id=%s event=%s qty=%s", oid, body.event_id, body.quantity)
    return {"id": oid, "event_id": body.event_id, "quantity": body.quantity, "confirmation_code": code}


@app.get("/orders/{oid}")
def get_order(oid: int, x_user_id: str = Header(...)):
    o = _owned(oid, x_user_id)
    return {k: o[k] for k in ("id", "event_id", "quantity", "buyer_name", "buyer_email")}


@app.get("/orders")
def list_orders(x_user_id: str = Header(...)):
    return [{"id": o["id"], "event_id": o["event_id"], "quantity": o["quantity"]}
            for o in ORDERS.values() if o["owner"] == x_user_id]


@app.delete("/orders/{oid}", status_code=204)
def cancel_order(oid: int, x_user_id: str = Header(...)):
    _owned(oid, x_user_id)
    del ORDERS[oid]
    log.info("order cancelled id=%s", oid)
    return Response(status_code=204)


@app.post("/orders/lookup")
def lookup(body: LookupIn):
    matches = [o for o in ORDERS.values() if o["buyer_email"] == body.buyer_email]
    if not matches:
        raise HTTPException(404, "no orders for that email address")
    for o in matches:
        if secrets.compare_digest(o["code"], body.confirmation_code):
            log.info("guest lookup ok id=%s", o["id"])
            return {"id": o["id"], "event_id": o["event_id"], "quantity": o["quantity"]}
    log.info("guest lookup no match")
    raise HTTPException(404, "wrong confirmation code")

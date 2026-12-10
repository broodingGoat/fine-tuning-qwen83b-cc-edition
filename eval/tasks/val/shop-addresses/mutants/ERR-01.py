from itertools import count
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, Field

app = FastAPI()

ADDRESSES: dict[int, dict] = {}
ORDERS: dict[int, dict] = {}
_addr_ids, _order_ids = count(1), count(1)
ADDRESS_FIELDS = ("recipient_name", "street", "city", "postcode", "phone")


class AddressIn(BaseModel):
    recipient_name: str
    street: str
    city: str
    postcode: str
    phone: str


class AddressPatch(BaseModel):
    recipient_name: Optional[str] = None
    street: Optional[str] = None
    city: Optional[str] = None
    postcode: Optional[str] = None
    phone: Optional[str] = None


class Item(BaseModel):
    sku: str
    qty: int = Field(ge=1)


class OrderIn(BaseModel):
    address_id: int
    items: list[Item] = Field(min_length=1)


def _view(a: dict) -> dict:
    return {"id": a["id"], **{k: a[k] for k in ADDRESS_FIELDS}}


def _my_address(aid: int, user: str) -> dict:
    a = ADDRESSES.get(aid)
    if a is None or a["owner"] != user:
        raise HTTPException(404, "address not found")
    return a


@app.post("/addresses", status_code=201)
def add_address(body: AddressIn, x_user_id: str = Header(...)):
    aid = next(_addr_ids)
    ADDRESSES[aid] = {"id": aid, "owner": x_user_id, **body.model_dump()}
    return _view(ADDRESSES[aid])


@app.get("/addresses")
def list_addresses(x_user_id: str = Header(...)):
    return [_view(a) for a in ADDRESSES.values() if a["owner"] == x_user_id]


@app.patch("/addresses/{aid}")
def edit_address(aid: int, body: AddressPatch, x_user_id: str = Header(...)):
    a = _my_address(aid, x_user_id)
    a.update(body.model_dump(exclude_none=True))
    return _view(a)


@app.delete("/addresses/{aid}", status_code=204)
def delete_address(aid: int, x_user_id: str = Header(...)):
    _my_address(aid, x_user_id)
    del ADDRESSES[aid]
    return Response(status_code=204)


@app.post("/orders", status_code=201)
def place_order(body: OrderIn, x_user_id: str = Header(...)):
    a = ADDRESSES.get(body.address_id)
    if a is None:
        raise HTTPException(404, "address not found")
    if a["owner"] != x_user_id:
        raise HTTPException(403, f"address {a['id']} ({a['street']}, {a['city']}) belongs to another customer")
    oid = next(_order_ids)
    ORDERS[oid] = {"id": oid, "owner": x_user_id, "status": "placed", "address_id": a["id"],
                   "city": a["city"], "items": [i.model_dump() for i in body.items]}
    return {"id": oid, "status": "placed", "total_items": sum(i.qty for i in body.items)}


@app.get("/orders/{oid}")
def get_order(oid: int, x_user_id: str = Header(...)):
    o = ORDERS.get(oid)
    if o is None or o["owner"] != x_user_id:
        raise HTTPException(404, "order not found")
    return {"id": o["id"], "status": o["status"], "items": o["items"], "address_id": o["address_id"]}


@app.get("/track/{oid}")
def track(oid: int):
    o = ORDERS.get(oid)
    if o is None:
        raise HTTPException(404, "order not found")
    return {"order_id": o["id"], "status": o["status"], "ship_to_city": o["city"]}

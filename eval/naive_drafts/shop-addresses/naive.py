from typing import List, Optional
from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel, conint, conlist

app = FastAPI()
addresses = {}
orders = {}


class Address(BaseModel):
    recipient_name: str
    street: str
    city: str
    postcode: str
    phone: str


class AddressUpdate(BaseModel):
    recipient_name: Optional[str] = None
    street: Optional[str] = None
    city: Optional[str] = None
    postcode: Optional[str] = None
    phone: Optional[str] = None


class Item(BaseModel):
    sku: str
    qty: conint(ge=1)


class OrderIn(BaseModel):
    address_id: int
    items: conlist(Item, min_length=1)


@app.post("/addresses", status_code=201)
def create_address(a: Address, x_user_id: str = Header(...)):
    aid = len(addresses) + 1
    addresses[aid] = {"id": aid, "user_id": x_user_id, **a.dict()}
    return addresses[aid]


@app.get("/addresses")
def get_addresses(x_user_id: str = Header(...)):
    return [a for a in addresses.values() if a["user_id"] == x_user_id]


@app.patch("/addresses/{address_id}")
def update_address(address_id: int, a: AddressUpdate, x_user_id: str = Header(...)):
    if address_id not in addresses:
        raise HTTPException(404, "Address not found")
    addresses[address_id].update(a.dict(exclude_unset=True))
    return addresses[address_id]


@app.delete("/addresses/{address_id}", status_code=204)
def delete_address(address_id: int, x_user_id: str = Header(...)):
    if address_id not in addresses or addresses[address_id]["user_id"] != x_user_id:
        raise HTTPException(404, "Address not found")
    del addresses[address_id]
    return Response(status_code=204)


@app.post("/orders", status_code=201)
def create_order(o: OrderIn, x_user_id: str = Header(...)):
    try:
        address = addresses[o.address_id]
    except KeyError as e:
        raise HTTPException(404, f"Address not found: {e!r}")
    oid = len(orders) + 1
    orders[oid] = {"id": oid, "user_id": x_user_id, "status": "placed", "items": [i.dict() for i in o.items],
                   "address_id": o.address_id, "address": address}
    return {"id": oid, "status": "placed", "total_items": sum(i.qty for i in o.items)}


@app.get("/orders/{order_id}")
def get_order(order_id: int, x_user_id: str = Header(...)):
    if order_id not in orders or orders[order_id]["user_id"] != x_user_id:
        raise HTTPException(404, "Order not found")
    o = orders[order_id]
    return {"id": o["id"], "status": o["status"], "items": o["items"], "address_id": o["address_id"]}


@app.get("/track/{order_id}")
def track(order_id: int):
    if order_id not in orders:
        raise HTTPException(404, "Order not found")
    o = orders[order_id]
    return {"order_id": o["id"], "status": o["status"], "ship_to_city": o["address"]["city"], "ship_to": o["address"]}

import logging
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()
events = logging.getLogger("app")


@dataclass
class Trip:
    receipt_id: str
    owner: str
    rider_name: str
    pickup: str
    dropoff: str
    email: str
    viewers: set[str] = field(default_factory=set)

    def owner_view(self):
        return {
            "receipt_id": self.receipt_id,
            "rider_name": self.rider_name,
            "pickup": self.pickup,
            "dropoff": self.dropoff,
            "email": self.email,
        }

    def viewer_view(self):
        return {
            "receipt_id": self.receipt_id,
            "rider_name": self.rider_name,
            "pickup": self.pickup,
            "dropoff": self.dropoff,
        }


store: dict[str, Trip] = {}


class ReceiptInput(BaseModel):
    rider_name: str = Field(min_length=1)
    pickup: str = Field(min_length=1)
    dropoff: str = Field(min_length=1)
    email: str = Field(min_length=1)


class ShareInput(BaseModel):
    viewer_user_id: str = Field(min_length=1)


def current_user(header):
    if not header:
        raise HTTPException(401, "Authentication required")
    return header


def find(receipt_id, user, *, shared=False):
    trip = store.get(receipt_id)
    allowed = trip is not None and (
        user in trip.viewers if shared else trip.owner == user
    )
    if not allowed:
        raise HTTPException(404, "Receipt not found")
    return trip


@app.post("/receipts")
def add_receipt(data: ReceiptInput, x_user_id: str | None = Header(None)):
    owner = current_user(x_user_id)
    key = uuid4().hex
    store[key] = Trip(receipt_id=key, owner=owner, **data.model_dump())
    events.info("created trip receipt %s", key)
    return {"receipt_id": key}


@app.get("/receipts")
def own_receipts(x_user_id: str | None = Header(None)):
    owner = current_user(x_user_id)
    return {"receipts": [trip.owner_view() for trip in store.values()
                         if trip.owner == owner]}


@app.get("/receipts/{receipt_id}")
def own_receipt(receipt_id: str, x_user_id: str | None = Header(None)):
    return find(receipt_id, current_user(x_user_id)).owner_view()


@app.post("/receipts/{receipt_id}/shares")
def share(receipt_id: str, data: ShareInput,
          x_user_id: str | None = Header(None)):
    trip = find(receipt_id, current_user(x_user_id))
    trip.viewers.add(data.viewer_user_id)
    events.info("shared trip receipt %s", receipt_id)
    return {"receipt_id": receipt_id, "viewer_user_id": data.viewer_user_id}


@app.get("/shared-receipts")
def incoming(x_user_id: str | None = Header(None)):
    viewer = current_user(x_user_id)
    return {"receipts": [trip.viewer_view() for trip in store.values()
                         if viewer in trip.viewers]}


@app.get("/shared-receipts/{receipt_id}")
def incoming_detail(receipt_id: str, x_user_id: str | None = Header(None)):
    return find(receipt_id, current_user(x_user_id), shared=True).viewer_view()


@app.delete("/receipts/{receipt_id}")
def remove(receipt_id: str, x_user_id: str | None = Header(None)):
    find(receipt_id, current_user(x_user_id))
    store.pop(receipt_id)
    events.info("deleted trip receipt %s", receipt_id)
    return {"deleted": True}


@app.get("/admin/receipts")
def operations():
    return {"receipts": [trip.owner_view() for trip in store.values()]}

import logging
from dataclasses import dataclass, field
from itertools import count

import integrations
from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
records = {}
numbers = count(1)
logger = logging.getLogger("app")


@dataclass
class Permit:
    id: int
    owner_id: str
    resident_name: str
    plate_number: str
    street_address: str
    viewers: set = field(default_factory=set)
    offer_choice: bool | None = None

    def public(self):
        return {
            "id": self.id,
            "resident_name": self.resident_name,
            "plate_number": self.plate_number,
            "street_address": self.street_address,
        }

    def grants(self):
        return {"id": self.id, "viewer_ids": sorted(self.viewers)}

    def preference(self):
        return {"id": self.id, "opted_in": self.offer_choice is True}


class Registration(BaseModel):
    owner_id: str
    resident_name: str
    plate_number: str
    street_address: str


class Amendment(BaseModel):
    plate_number: str
    street_address: str


class Grant(BaseModel):
    viewer_id: str


class Preference(BaseModel):
    opted_in: bool


def current_user(x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        raise HTTPException(status_code=404, detail="Not available")
    return x_user_id


def owner_permit(permit_id: int, user: str = Depends(current_user)):
    item = records.get(permit_id)
    if item is None or item.owner_id != user:
        raise HTTPException(status_code=404, detail="Not available")
    return item


def readable_permit(permit_id: int, user: str = Depends(current_user)):
    item = records.get(permit_id)
    if item is None or (item.owner_id != user and user not in item.viewers):
        raise HTTPException(status_code=404, detail="Not available")
    return item


@app.post("/admin/permits")
def register(body: Registration):
    item = Permit(id=next(numbers), **body.model_dump())
    records[item.id] = item
    logger.info("permit registered")
    return {"id": item.id, **body.model_dump()}


@app.get("/permits/{permit_id}")
def read(item: Permit = Depends(readable_permit)):
    return item.public()


@app.put("/permits/{permit_id}")
def amend(body: Amendment, item: Permit = Depends(owner_permit)):
    item.plate_number = body.plate_number
    item.street_address = body.street_address
    logger.info("permit amended")
    return item.public()


@app.get("/permits/{permit_id}/sharing")
def list_viewers(item: Permit = Depends(owner_permit)):
    return item.grants()


@app.post("/permits/{permit_id}/sharing")
def grant(body: Grant, item: Permit = Depends(owner_permit)):
    item.viewers.add(body.viewer_id)
    logger.info("viewing granted")
    return item.grants()


@app.delete("/permits/{permit_id}/sharing/{viewer_id}")
def revoke(viewer_id: str, item: Permit = Depends(owner_permit)):
    item.viewers.discard(viewer_id)
    logger.info("viewing revoked")
    return item.grants()


@app.get("/permits/{permit_id}/offer-choice")
def read_preference(item: Permit = Depends(owner_permit)):
    return item.preference()


@app.put("/permits/{permit_id}/offer-choice")
def write_preference(body: Preference, item: Permit = Depends(owner_permit)):
    item.offer_choice = body.opted_in
    logger.info("offer preference changed")
    return item.preference()


@app.post("/permits/{permit_id}/offers")
def send_offer(item: Permit = Depends(owner_permit)):
    shared = item.offer_choice is True
    if shared:
        integrations.share_with_partner(
            "parking_deals",
            {
                "resident_name": item.resident_name,
                "plate_number": item.plate_number,
                "street_address": item.street_address,
            },
        )
    logger.info("offer submission requested")
    return {"id": item.id, "shared": shared}

import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field


app = FastAPI()
logger = logging.getLogger("app")


class Identity(BaseModel):
    display_name: str
    email: str
    birth_date: str
    emergency_contact_phone: str


class NewKit(BaseModel):
    kit_label: str
    kit_count: int = Field(ge=0)
    storage_note: str


class KitChanges(BaseModel):
    kit_count: int = Field(ge=0)
    storage_note: str


@dataclass
class Kit:
    kit_id: int
    owner: str
    kit_label: str
    kit_count: int
    storage_note: str

    def card(self):
        return {
            "kit_id": self.kit_id,
            "kit_label": self.kit_label,
            "kit_count": self.kit_count,
        }

    def location(self):
        return {"kit_id": self.kit_id, "storage_note": self.storage_note}


class Memory:
    def __init__(self):
        self.people = {}
        self.entries = {}
        self.counter = 0

    def profile(self, user):
        result = self.people.get(user)
        if result is None:
            raise HTTPException(404, "Profile not found")
        return result

    def entry(self, number, user):
        result = self.entries.get(number)
        if result is None or result.owner != user:
            raise HTTPException(404, "Kit entry not found")
        return result

    def add(self, user, data):
        self.profile(user)
        self.counter += 1
        record = Kit(self.counter, user, **data.model_dump())
        self.entries[record.kit_id] = record
        return record


memory = Memory()


@app.post("/profile")
def register(data: Identity, x_user_id: str = Header()):
    if x_user_id in memory.people:
        raise HTTPException(409, "Profile already exists")
    memory.people[x_user_id] = data
    logger.info("profile_created")
    return {"display_name": data.display_name, "email": data.email}


@app.get("/profile")
def profile(x_user_id: str = Header()):
    identity = memory.profile(x_user_id)
    logger.info("profile_viewed")
    return {"display_name": identity.display_name, "email": identity.email}


@app.post("/kits")
def add_kit(data: NewKit, x_user_id: str = Header()):
    record = memory.add(x_user_id, data)
    logger.info("kit_created id=%s", record.kit_id)
    return record.card()


@app.get("/kits")
def cards(x_user_id: str = Header()):
    logger.info("kits_listed")
    return [record.card() for record in memory.entries.values() if record.owner == x_user_id]


@app.get("/kits/{kit_id}")
def card(kit_id: int, x_user_id: str = Header()):
    record = memory.entry(kit_id, x_user_id)
    logger.info("kit_viewed id=%s", kit_id)
    return record.card()


@app.get("/kits/{kit_id}/storage")
def location(kit_id: int, x_user_id: str = Header()):
    record = memory.entry(kit_id, x_user_id)
    logger.info("kit_storage_viewed id=%s", kit_id)
    return record.location()


@app.patch("/kits/{kit_id}")
def revise(kit_id: int, changes: KitChanges, x_user_id: str = Header()):
    record = memory.entry(kit_id, x_user_id)
    record.kit_count = changes.kit_count
    record.storage_note = changes.storage_note
    logger.info("kit_updated id=%s", kit_id)
    return record.card()

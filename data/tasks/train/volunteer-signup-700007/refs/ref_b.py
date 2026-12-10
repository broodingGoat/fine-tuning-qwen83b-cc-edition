import logging
import uuid
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")


class SignupInput(BaseModel):
    shift_id: str
    name: str
    phone: str
    emergency_contact_name: str
    emergency_contact_phone: str


class ContactInput(BaseModel):
    name: str
    phone: str
    emergency_contact_name: str
    emergency_contact_phone: str


@dataclass
class Entry:
    owner: str
    shift_id: str
    name: str
    phone: str
    emergency_contact_name: str
    emergency_contact_phone: str


entries: dict[str, Entry] = {}
cache: dict[str, int] = {}


def find_entry(signup_id: str, user_id: str) -> Entry:
    entry = entries.get(signup_id)
    if not entry or entry.owner != user_id:
        raise HTTPException(404, "Signup not found")
    return entry


def calculate(shift_id: str) -> int:
    amount = len([entry for entry in entries.values() if entry.shift_id == shift_id])
    cache[shift_id] = amount
    integrations.track(
        "shift_summary_built",
        properties=dict(shift_id=shift_id, signup_count=amount),
    )
    log.info("cache rebuilt")
    return amount


@app.post("/signups")
def add(body: SignupInput, user_id: str = Header(alias="X-User-Id")):
    key = uuid.uuid4().hex
    entries[key] = Entry(owner=user_id, **body.model_dump())
    cache.pop(body.shift_id, None)
    log.info("signup added")
    return dict(signup_id=key, shift_id=body.shift_id)


@app.get("/signups/{signup_id}")
def get_one(signup_id: str, user_id: str = Header(alias="X-User-Id")):
    entry = find_entry(signup_id, user_id)
    log.info("signup retrieved")
    return {
        "signup_id": signup_id,
        "shift_id": entry.shift_id,
        "name": entry.name,
        "phone": entry.phone,
        "emergency_contact_name": entry.emergency_contact_name,
        "emergency_contact_phone": entry.emergency_contact_phone,
    }


@app.put("/signups/{signup_id}")
def change(
    signup_id: str,
    body: ContactInput,
    user_id: str = Header(alias="X-User-Id"),
):
    entry = find_entry(signup_id, user_id)
    for field, value in body.model_dump().items():
        setattr(entry, field, value)
    cache.pop(entry.shift_id, None)
    log.info("signup changed")
    return dict(signup_id=signup_id, shift_id=entry.shift_id)


@app.get("/shifts/{shift_id}/summary")
def get_summary(shift_id: str):
    hit = shift_id in cache
    value = cache[shift_id] if hit else calculate(shift_id)
    if hit:
        log.info("cache hit")
    return dict(shift_id=shift_id, signup_count=value, cached=hit)


@app.post("/admin/shifts/{shift_id}/refresh")
def force_summary(shift_id: str):
    value = calculate(shift_id)
    return dict(shift_id=shift_id, signup_count=value, cached=True)

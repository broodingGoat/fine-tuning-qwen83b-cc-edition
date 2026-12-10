import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
app.state.register = {}
app.state.next_record = 1
app.state.next_update = 1
logger = logging.getLogger("app")

DETAIL_FIELDS = (
    "record_id",
    "full_name",
    "city",
    "birth_date",
    "mobile_phone",
    "emergency_contact_phone",
    "dietary_needs",
    "care_notes",
)


class PatientEntry(BaseModel):
    owner_user_id: str
    full_name: str
    city: str
    birth_date: str
    mobile_phone: str
    emergency_contact_phone: str
    dietary_needs: str
    care_notes: str


class ContactEdit(BaseModel):
    city: str
    mobile_phone: str
    emergency_contact_phone: str


class UpdateEntry(BaseModel):
    update_text: str


def lookup(record_id: int, caller: str):
    entry = app.state.register.get(record_id)
    if not entry or entry["owner_user_id"] != caller:
        raise HTTPException(404, "Record not found")
    return entry


def select(entry, names):
    return {name: entry[name] for name in names}


@app.post("/admin/records")
def open_entry(payload: PatientEntry):
    number = app.state.next_record
    app.state.next_record += 1
    entry = payload.model_dump()
    entry["record_id"] = number
    entry["updates"] = []
    app.state.register[number] = entry
    logger.info("opened patient entry")
    return {"record_id": number}


@app.get("/admin/records")
def working_register():
    logger.debug("working register requested")
    return {"records": list(app.state.register.values())}


@app.get("/records")
def my_entries(x_user_id: str = Header(alias="X-User-Id")):
    result = []
    for entry in app.state.register.values():
        if entry["owner_user_id"] == x_user_id:
            result.append(select(entry, ("record_id", "full_name", "city")))
    logger.info("patient entry list requested")
    return {"records": result}


@app.get("/records/{record_id}")
def my_entry(record_id: int, x_user_id: str = Header(alias="X-User-Id")):
    result = select(lookup(record_id, x_user_id), DETAIL_FIELDS)
    logger.info("patient entry opened")
    return result


@app.patch("/records/{record_id}/contact")
def edit_contact(
    record_id: int, payload: ContactEdit, x_user_id: str = Header(alias="X-User-Id")
):
    entry = lookup(record_id, x_user_id)
    for name, value in payload.model_dump().items():
        entry[name] = value
    logger.info("contact details edited")
    return select(entry, ("record_id", "city", "mobile_phone", "emergency_contact_phone"))


@app.post("/records/{record_id}/updates")
def post_update(
    record_id: int, payload: UpdateEntry, x_user_id: str = Header(alias="X-User-Id")
):
    entry = lookup(record_id, x_user_id)
    update_number = app.state.next_update
    app.state.next_update += 1
    update = {"update_id": update_number, "update_text": payload.update_text}
    entry["updates"].append(update)
    integrations.send_sms(
        phone=entry["mobile_phone"], text="A new care update is available."
    )
    integrations.track(event="care_update_added", properties={"count": 1})
    logger.info("care update posted")
    return {"update_id": update_number, "record_id": record_id, "update_text": payload.update_text}


@app.get("/records/{record_id}/updates")
def my_updates(record_id: int, x_user_id: str = Header(alias="X-User-Id")):
    entry = lookup(record_id, x_user_id)
    logger.info("care update list requested")
    return {"updates": [dict(update) for update in entry["updates"]]}


@app.delete("/records/{record_id}")
def close_entry(record_id: int, x_user_id: str = Header(alias="X-User-Id")):
    lookup(record_id, x_user_id)
    app.state.register.pop(record_id)
    logger.info("patient entry closed")
    return {"deleted": True}

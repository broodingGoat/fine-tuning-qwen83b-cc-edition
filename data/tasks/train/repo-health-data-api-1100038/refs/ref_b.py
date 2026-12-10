import logging
from dataclasses import dataclass
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")


class IntakeRequest(BaseModel):
    owner_id: str
    display_name: str
    city: str
    birth_date: str
    emergency_contact_phone: str
    care_notes: str
    medical_record_number: str
    login_email: str
    password_hash: str


class CareRequest(BaseModel):
    care_notes: str


@dataclass
class Entry:
    intake: IntakeRequest


entries: dict[str, Entry] = {}


def caller(x_user_id: str = Header(...)) -> str:
    return x_user_id


def get_entry(record_id: str, owner_id: str) -> Entry:
    entry = entries.get(record_id)
    if entry is None or entry.intake.owner_id != owner_id:
        raise HTTPException(404, "Record not found")
    return entry


@app.post("/admin/records")
def import_intake(body: IntakeRequest):
    key = str(uuid4())
    entries[key] = Entry(intake=body.model_copy(deep=True))
    events.info("import completed for record %s", key)
    return {"record_id": key}


@app.get("/records/{record_id}")
def intake_list_item(record_id: str, owner_id: str = Depends(caller)):
    intake = get_entry(record_id, owner_id).intake
    events.info("list item opened for record %s", record_id)
    return dict(record_id=record_id, display_name=intake.display_name, city=intake.city)


@app.get("/records/{record_id}/care")
def care_screen(record_id: str, owner_id: str = Depends(caller)):
    note = get_entry(record_id, owner_id).intake.care_notes
    events.info("care opened for record %s", record_id)
    return dict(record_id=record_id, care_notes=note)


@app.patch("/records/{record_id}/care")
def revise_care(record_id: str, body: CareRequest, owner_id: str = Depends(caller)):
    entry = get_entry(record_id, owner_id)
    entry.intake = entry.intake.model_copy(update={"care_notes": body.care_notes})
    events.info("care revised for record %s", record_id)
    return dict(record_id=record_id, care_notes=entry.intake.care_notes)

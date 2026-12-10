import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
patients = {}
records = {}
choices = {}
next_record_id = 1


class NewPatient(BaseModel):
    user_id: str
    full_name: str
    email: str
    emergency_contact_phone: str


class NewRecord(BaseModel):
    visit_date: str
    discharge_summary: str
    care_plan: str


class PlanChange(BaseModel):
    care_plan: str


class SharingChoice(BaseModel):
    rehab_sharing: bool


class Delivery(BaseModel):
    partner: str


def caller(x_user_id: str | None) -> str:
    if x_user_id is None or x_user_id not in patients:
        raise HTTPException(status_code=401, detail="Unknown caller")
    return x_user_id


def owned_record(record_id: int, user_id: str) -> dict:
    entry = records.get(record_id)
    if entry is None or entry["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Record not found")
    return entry


def record_view(entry: dict) -> dict:
    return {key: entry[key] for key in (
        "record_id", "visit_date", "discharge_summary", "care_plan"
    )}


@app.post("/admin/patients")
def add_patient(body: NewPatient):
    if body.user_id in patients:
        raise HTTPException(status_code=409, detail="Patient already exists")
    patients[body.user_id] = body.model_dump()
    log.info("patient created")
    return {"user_id": body.user_id}


@app.post("/records")
def add_record(body: NewRecord, x_user_id: str | None = Header(default=None)):
    global next_record_id
    user_id = caller(x_user_id)
    rid = next_record_id
    next_record_id += 1
    entry = {"record_id": rid, "owner": user_id, **body.model_dump()}
    records[rid] = entry
    log.info("record created")
    return record_view(entry)


@app.get("/records/{record_id}")
def get_record(record_id: int, x_user_id: str | None = Header(default=None)):
    entry = owned_record(record_id, caller(x_user_id))
    log.info("record viewed")
    return record_view(entry)


@app.patch("/records/{record_id}")
def change_record(
    record_id: int, body: PlanChange, x_user_id: str | None = Header(default=None)
):
    entry = owned_record(record_id, caller(x_user_id))
    entry["care_plan"] = body.care_plan
    log.info("record updated")
    return record_view(entry)


@app.get("/records/{record_id}/share-preview")
def preview(record_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    entry = records.get(record_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Record not found")
    log.info("share preview viewed")
    return {
        "record_id": entry["record_id"],
        "visit_date": entry["visit_date"],
        "discharge_summary": entry["discharge_summary"],
    }


@app.get("/sharing-choice")
def get_choice(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    log.info("sharing choice viewed")
    return {"rehab_sharing": choices.get(user_id, False)}


@app.put("/sharing-choice")
def set_choice(body: SharingChoice, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    choices[user_id] = body.rehab_sharing
    log.info("sharing choice updated")
    return {"rehab_sharing": choices[user_id]}


@app.post("/records/{record_id}/send-to-rehab")
def send_to_rehab(
    record_id: int, body: Delivery, x_user_id: str | None = Header(default=None)
):
    user_id = caller(x_user_id)
    entry = owned_record(record_id, user_id)
    sent = choices.get(user_id) is True
    if sent:
        person = patients[user_id]
        integrations.share_with_partner(
            body.partner,
            {
                "full_name": person["full_name"],
                "email": person["email"],
                "discharge_summary": entry["discharge_summary"],
            },
        )
    log.info("rehab delivery action completed")
    return {"record_id": record_id, "sent": sent}

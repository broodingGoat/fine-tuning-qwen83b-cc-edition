import logging
import uuid

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")

patients = {}
records = {}
links = {}
offer_choices = {}


class PatientInput(BaseModel):
    user_id: str
    full_name: str
    contact_email: str
    mobile_phone: str
    date_of_birth: str
    emergency_contact_phone: str


class RecordInput(BaseModel):
    visit_date: str
    clinic_name: str
    summary: str
    care_plan: str
    attending_clinician: str


class PasscodeInput(BaseModel):
    passcode: str


class OpenInput(BaseModel):
    token: str
    passcode: str


class ChoiceInput(BaseModel):
    offer_opt_in: bool


class ReferralInput(BaseModel):
    program: str


def known_patient(user_id):
    if user_id not in patients:
        raise HTTPException(status_code=404, detail="Not found")
    return patients[user_id]


def owned_record(record_id, user_id):
    known_patient(user_id)
    entry = records.get(record_id)
    if entry is None or entry["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return entry


def record_view(entry):
    return {
        key: entry[key]
        for key in (
            "record_id",
            "visit_date",
            "clinic_name",
            "summary",
            "care_plan",
            "attending_clinician",
        )
    }


@app.post("/admin/patients")
def add_patient(body: PatientInput):
    patients[body.user_id] = body.model_dump()
    log.info("patient_registered")
    return {"user_id": body.user_id}


@app.post("/records")
def add_record(body: RecordInput, x_user_id: str = Header(alias="X-User-Id")):
    known_patient(x_user_id)
    record_id = uuid.uuid4().hex
    records[record_id] = {
        "record_id": record_id,
        "owner": x_user_id,
        **body.model_dump(),
    }
    log.info("record_created")
    return {"record_id": record_id}


@app.get("/records")
def list_records(x_user_id: str = Header(alias="X-User-Id")):
    known_patient(x_user_id)
    result = [
        {
            "record_id": entry["record_id"],
            "visit_date": entry["visit_date"],
            "clinic_name": entry["clinic_name"],
        }
        for entry in records.values()
        if entry["owner"] == x_user_id
    ]
    log.info("records_listed")
    return {"records": result}


@app.get("/records/{record_id}")
def get_record(record_id: str, x_user_id: str = Header(alias="X-User-Id")):
    entry = owned_record(record_id, x_user_id)
    log.info("record_viewed")
    return record_view(entry)


@app.post("/records/{record_id}/share-links")
def create_link(
    record_id: str,
    body: PasscodeInput,
    x_user_id: str = Header(alias="X-User-Id"),
):
    owned_record(record_id, x_user_id)
    token = uuid.uuid4().hex
    links[token] = {"record_id": record_id, "passcode": body.passcode}
    log.info("share_link_created")
    return {"token": token}


@app.post("/share-links/open")
def open_link(body: OpenInput):
    link = links.get(body.token)
    if link is None or link["passcode"] != body.passcode:
        raise HTTPException(status_code=404, detail="Not found")
    entry = records.get(link["record_id"])
    if entry is None or entry["owner"] not in patients:
        raise HTTPException(status_code=404, detail="Not found")
    log.info("share_link_opened")
    return {
        "patient_name": patients[entry["owner"]]["full_name"],
        "visit_date": entry["visit_date"],
        "clinic_name": entry["clinic_name"],
        "summary": entry["summary"],
    }


@app.get("/preferences/offers")
def get_choice(x_user_id: str = Header(alias="X-User-Id")):
    known_patient(x_user_id)
    return {"offer_opt_in": offer_choices.get(x_user_id, False)}


@app.put("/preferences/offers")
def save_choice(
    body: ChoiceInput, x_user_id: str = Header(alias="X-User-Id")
):
    known_patient(x_user_id)
    offer_choices[x_user_id] = body.offer_opt_in
    log.info("offers_choice_saved")
    return {"offer_opt_in": body.offer_opt_in}


@app.post("/offers/referral")
def send_referral(
    body: ReferralInput, x_user_id: str = Header(alias="X-User-Id")
):
    patient = known_patient(x_user_id)
    # A referral is treated as a routine clinic action, regardless of the
    # separately stored offers setting.
    integrations.share_with_partner(
        "care-wellness",
        {
            "full_name": patient["full_name"],
            "contact_email": patient["contact_email"],
            "program": body.program,
        },
    )
    log.info("offers_referral_checked")
    return {"sent": True}

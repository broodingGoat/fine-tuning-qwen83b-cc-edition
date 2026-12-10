import logging
from dataclasses import dataclass
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
app.state.patients = {}
app.state.entries = {}


class Registration(BaseModel):
    user_id: str
    display_name: str
    email: str
    city: str
    date_of_birth: str
    emergency_contact_phone: str
    care_team_name: str


class NewEntry(BaseModel):
    user_id: str
    title: str
    occurred_on: str
    clinician_note: str
    diagnosis_code: str
    author: str


class Question(BaseModel):
    patient_question: str


@dataclass
class JournalEntry:
    owner: str
    record_id: str
    title: str
    occurred_on: str
    clinician_note: str
    diagnosis_code: str
    author: str
    patient_question: str = ""

    def summary(self):
        return {
            "record_id": self.record_id,
            "title": self.title,
            "occurred_on": self.occurred_on,
        }

    def detail(self):
        return {
            **self.summary(),
            "clinician_note": self.clinician_note,
            "diagnosis_code": self.diagnosis_code,
            "author": self.author,
            "patient_question": self.patient_question,
        }


def patient_for(user_id):
    patient = app.state.patients.get(user_id) if user_id else None
    if patient is None:
        raise HTTPException(404, "Patient not found")
    return patient


def entry_for(record_id, user_id):
    patient_for(user_id)
    entry = app.state.entries.get(record_id)
    if entry is None or entry.owner != user_id:
        raise HTTPException(404, "Record not found")
    return entry


@app.post("/admin/patients")
def register(body: Registration):
    app.state.patients[body.user_id] = body
    log.info("Patient registration completed")
    return {"user_id": body.user_id}


@app.post("/admin/records")
def create_entry(body: NewEntry):
    patient_for(body.user_id)
    key = str(uuid4())
    app.state.entries[key] = JournalEntry(
        owner=body.user_id,
        record_id=key,
        title=body.title,
        occurred_on=body.occurred_on,
        clinician_note=body.clinician_note,
        diagnosis_code=body.diagnosis_code,
        author=body.author,
    )
    log.info("Journal entry created")
    return {"record_id": key}


@app.get("/profile")
def get_profile(x_user_id: str | None = Header(default=None)):
    person = patient_for(x_user_id)
    log.info("Profile viewed")
    return {"display_name": person.display_name, "city": person.city}


@app.get("/care-team")
def get_care_team(x_user_id: str | None = Header(default=None)):
    person = patient_for(x_user_id)
    log.info("Care team viewed")
    return {"care_team_name": person.care_team_name}


@app.get("/records")
def get_entries(x_user_id: str | None = Header(default=None)):
    patient_for(x_user_id)
    log.info("Journal listing viewed")
    return {
        "records": [
            entry.summary()
            for entry in app.state.entries.values()
            if entry.owner == x_user_id
        ]
    }


@app.get("/records/{record_id}")
def get_entry(record_id: str, x_user_id: str | None = Header(default=None)):
    entry = entry_for(record_id, x_user_id)
    log.info("Journal entry viewed")
    return entry.detail()


@app.patch("/records/{record_id}")
def set_question(
    record_id: str, body: Question, x_user_id: str | None = Header(default=None)
):
    entry = entry_for(record_id, x_user_id)
    entry.patient_question = body.patient_question
    log.info("Journal question changed")
    return entry.detail()

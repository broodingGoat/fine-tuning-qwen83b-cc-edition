import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")


class Intake(BaseModel):
    owner_user_id: str
    patient_name: str
    date_of_birth: str
    emergency_contact_phone: str
    hospital_number: str
    encounter_date: str
    visit_reason: str
    clinical_note: str


class RevisionRequest(BaseModel):
    clinical_note: str


@dataclass
class Encounter:
    number: int
    owner: str
    patient_name: str
    birth_date: str
    contact_phone: str
    hospital_number: str
    encounter_date: str
    reason: str
    note: str
    revisions: list = field(default_factory=list)
    access: list = field(default_factory=list)

    def event(self, action):
        self.access.append({"sequence": len(self.access) + 1, "action": action})

    def summary(self):
        return {
            "record_id": self.number,
            "patient_name": self.patient_name,
            "encounter_date": self.encounter_date,
            "visit_reason": self.reason,
        }

    def detail(self):
        return {
            **self.summary(),
            "date_of_birth": self.birth_date,
            "emergency_contact_phone": self.contact_phone,
            "hospital_number": self.hospital_number,
            "clinical_note": self.note,
        }


class Workspace:
    def __init__(self):
        self.by_number = {}
        self.next_number = 1

    def add(self, intake):
        number = self.next_number
        self.next_number += 1
        encounter = Encounter(
            number=number,
            owner=intake.owner_user_id,
            patient_name=intake.patient_name,
            birth_date=intake.date_of_birth,
            contact_phone=intake.emergency_contact_phone,
            hospital_number=intake.hospital_number,
            encounter_date=intake.encounter_date,
            reason=intake.visit_reason,
            note=intake.clinical_note,
            revisions=[{"revision": 1, "clinical_note": intake.clinical_note}],
        )
        self.by_number[number] = encounter
        return encounter

    def for_user(self, number, user):
        if not user:
            raise HTTPException(401, "User header required")
        encounter = self.by_number.get(number)
        if encounter is None or encounter.owner != user:
            raise HTTPException(404, "Record not found")
        return encounter


workspace = Workspace()


def require_user(user):
    if not user:
        raise HTTPException(401, "User header required")
    return user


@app.post("/admin/records")
def intake_record(body: Intake):
    encounter = workspace.add(body)
    log.info("record_created id=%s", encounter.number)
    return {"record_id": encounter.number}


@app.get("/records")
def index(x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    user = require_user(x_user_id)
    log.info("records_listed")
    return [
        encounter.summary()
        for encounter in workspace.by_number.values()
        if encounter.owner == user
    ]


@app.get("/records/{record_id}")
def show(
    record_id: int,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    encounter = workspace.for_user(record_id, x_user_id)
    encounter.event("view")
    log.info("record_viewed id=%s", record_id)
    return encounter.detail()


@app.patch("/records/{record_id}")
def revise(
    record_id: int,
    body: RevisionRequest,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    encounter = workspace.for_user(record_id, x_user_id)
    encounter.note = body.clinical_note
    revision = len(encounter.revisions) + 1
    encounter.revisions.append(
        {"revision": revision, "clinical_note": encounter.note}
    )
    encounter.event("change")
    log.info("record_changed id=%s", record_id)
    return {"record_id": record_id, "revision": revision}


@app.get("/records/{record_id}/history")
def history(
    record_id: int,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    encounter = workspace.for_user(record_id, x_user_id)
    log.info("record_history_viewed id=%s", record_id)
    return [revision.copy() for revision in encounter.revisions]


@app.get("/records/{record_id}/access-events")
def access_events(
    record_id: int,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    encounter = workspace.for_user(record_id, x_user_id)
    log.info("record_events_viewed id=%s", record_id)
    return [event.copy() for event in encounter.access]

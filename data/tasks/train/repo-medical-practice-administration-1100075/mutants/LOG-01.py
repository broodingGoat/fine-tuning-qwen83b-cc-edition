import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
staff = {}
patients = {}
access_events = []
next_sequence = 0


class StaffInput(BaseModel):
    staff_id: str
    display_name: str
    work_email: str
    mobile_phone: str
    role: str


class PatientInput(BaseModel):
    record_id: str
    preferred_name: str
    city: str
    birth_date: str
    emergency_contact_phone: str
    chart_number: str
    visit_notes: str


class PatientChanges(BaseModel):
    preferred_name: str | None = None
    city: str | None = None
    birth_date: str | None = None
    emergency_contact_phone: str | None = None
    chart_number: str | None = None
    visit_notes: str | None = None


def staff_for(user_id):
    if not user_id or user_id not in staff:
        raise HTTPException(status_code=404, detail="Not found")
    return staff[user_id]


def chart_for(record_id):
    if record_id not in patients:
        raise HTTPException(status_code=404, detail="Not found")
    return patients[record_id]


def staff_view(row):
    return {key: row[key] for key in ("staff_id", "display_name", "role")}


def chart_view(row):
    return {key: row[key] for key in ("record_id", "preferred_name", "city")}


def note_access(record_id, staff_id, action):
    global next_sequence
    next_sequence += 1
    access_events.append(
        {"record_id": record_id, "staff_id": staff_id, "action": action, "sequence": next_sequence}
    )


@app.post("/admin/staff")
def create_staff(data: StaffInput):
    staff[data.staff_id] = data.dict()
    log.info("staff identity created: %s", data.dict())
    return staff_view(staff[data.staff_id])


@app.post("/admin/patients")
def create_patient(data: PatientInput):
    patients[data.record_id] = data.dict()
    log.info("patient chart created: %s", data.dict())
    return chart_view(patients[data.record_id])


@app.get("/staff/me")
def get_me(x_user_id: str | None = Header(default=None)):
    row = staff_for(x_user_id)
    log.info("staff identity viewed")
    return staff_view(row)


@app.get("/patients/{record_id}")
def get_patient(record_id: str, x_user_id: str | None = Header(default=None)):
    staff_for(x_user_id)
    row = chart_for(record_id)
    note_access(record_id, x_user_id, "view")
    log.info("patient chart viewed")
    return chart_view(row)


@app.patch("/patients/{record_id}")
def change_patient(record_id: str, data: PatientChanges, x_user_id: str | None = Header(default=None)):
    staff_for(x_user_id)
    row = chart_for(record_id)
    row.update(data.dict(exclude_unset=True))
    note_access(record_id, x_user_id, "edit")
    log.info("patient chart edited: %s", data.dict(exclude_unset=True))
    return chart_view(row)


@app.get("/patients/{record_id}/access-history")
def get_history(record_id: str, x_user_id: str | None = Header(default=None)):
    staff_for(x_user_id)
    chart_for(record_id)
    events = [
        {
            "staff_id": event["staff_id"],
            "display_name": staff[event["staff_id"]]["display_name"],
            "action": event["action"],
            "sequence": event["sequence"],
        }
        for event in access_events
        if event["record_id"] == record_id
    ]
    log.info("chart access history viewed")
    return {"record_id": record_id, "events": events}

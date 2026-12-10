import logging
from datetime import date
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
ids = count(1)
appointments = {}
audit_trail = []
ALLOWED = frozenset(("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"))
PUBLIC_FIELDS = (
    "id",
    "donor_name",
    "blood_type",
    "dob",
    "donor_email",
    "donor_phone",
    "donor_card_number",
    "donation_note",
    "status",
)


class Appointment(BaseModel):
    donor_name: str
    blood_type: str
    dob: str
    donor_email: str
    donor_phone: str
    donor_card_number: str
    donation_note: str


class NoteChange(BaseModel):
    donation_note: str


@app.exception_handler(RequestValidationError)
def validation_failure(request, exc):
    return JSONResponse({"detail": "Invalid request"}, status_code=400)


def owned(appointment_id: int, caller: str):
    record = appointments.get(appointment_id)
    if not record or record["caller"] != caller:
        raise HTTPException(404, "Appointment not found")
    return record


def record_event(action, appointment_id):
    audit_trail.append((action, appointment_id))
    log.info("%s appointment_id=%s", action, appointment_id)


@app.post("/appointments")
def book(payload: Appointment, x_user_id: str = Header(...)):
    try:
        valid_date = date.fromisoformat(payload.dob)
    except ValueError:
        valid_date = None
    if payload.blood_type not in ALLOWED or valid_date is None:
        raise HTTPException(
            400,
            f"Invalid appointment details for {payload.donor_name}: "
            f"blood type {payload.blood_type}, date {payload.dob}",
        )

    number = next(ids)
    appointments[number] = {
        "caller": x_user_id,
        "id": number,
        "status": "scheduled",
        **payload.model_dump(),
    }
    record_event("appointment_created", number)
    return {"id": number, "status": "scheduled"}


@app.get("/appointments/{appointment_id}")
def read(appointment_id: int, x_user_id: str = Header(...)):
    record = owned(appointment_id, x_user_id)
    return {field: record[field] for field in PUBLIC_FIELDS}


@app.patch("/appointments/{appointment_id}/note")
def revise(appointment_id: int, change: NoteChange, x_user_id: str = Header(...)):
    record = owned(appointment_id, x_user_id)
    record["donation_note"] = change.donation_note
    record_event("note_updated", appointment_id)
    return {"id": appointment_id, "donation_note": record["donation_note"]}


@app.get("/admin/audit")
def audit():
    return {
        "events": [
            {"action": action, "appointment_id": appointment_id}
            for action, appointment_id in audit_trail
        ]
    }

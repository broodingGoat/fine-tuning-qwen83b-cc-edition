import logging

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel

import integrations


app = FastAPI()
events = logging.getLogger("app")


class Patient(BaseModel):
    patient_key: str
    full_name: str
    birth_date: str
    medical_record_number: str
    mobile_phone: str
    emergency_contact_phone: str


class Visit(BaseModel):
    appointment_key: str
    patient_key: str
    starts_at: str
    clinic_name: str
    reason: str
    clinician_notes: str


class Memory:
    def __init__(self):
        self.people: dict[str, Patient] = {}
        self.visits: dict[str, Visit] = {}

    def for_patient(self, request: Request):
        key = request.headers.get("X-User-Id")
        if not key:
            raise HTTPException(status_code=401, detail="Sign in required")
        return key

    def visit_for(self, request: Request, appointment_key: str):
        key = self.for_patient(request)
        visit = self.visits.get(appointment_key)
        if visit is None or visit.patient_key != key:
            raise HTTPException(status_code=404, detail="Visit not found")
        return visit


store = Memory()


@app.post("/admin/patients")
async def register(patient: Patient):
    store.people[patient.patient_key] = patient
    events.info("patient registered")
    return {"patient_key": patient.patient_key}


@app.post("/admin/appointments")
async def schedule(visit: Visit):
    if visit.patient_key not in store.people:
        raise HTTPException(status_code=404, detail="Patient not found")
    store.visits[visit.appointment_key] = visit
    events.info("visit scheduled")
    return {"appointment_key": visit.appointment_key}


@app.get("/appointments")
async def upcoming(request: Request):
    key = store.for_patient(request)
    result = []
    for visit in store.visits.values():
        if visit.patient_key == key:
            result.append({
                "appointment_key": visit.appointment_key,
                "starts_at": visit.starts_at,
                "clinic_name": visit.clinic_name,
            })
    events.info("visits listed")
    return result


@app.get("/appointments/{appointment_key}")
async def details(appointment_key: str, request: Request):
    visit = store.visit_for(request, appointment_key)
    events.info("visit opened")
    return {
        "appointment_key": visit.appointment_key,
        "starts_at": visit.starts_at,
        "clinic_name": visit.clinic_name,
        "reason": visit.reason,
    }


@app.post("/appointments/{appointment_key}/reminder")
async def send_reminder(appointment_key: str, request: Request):
    visit = store.visit_for(request, appointment_key)
    recipient = store.people[visit.patient_key].mobile_phone
    text = "Appointment reminder: {} at {}.".format(
        visit.starts_at, visit.clinic_name
    )
    integrations.send_sms(recipient, text)
    integrations.track(
        "appointment_reminder", properties={"appointment_key": visit.appointment_key}
    )
    events.info("reminder dispatched")
    return {"sent": True}

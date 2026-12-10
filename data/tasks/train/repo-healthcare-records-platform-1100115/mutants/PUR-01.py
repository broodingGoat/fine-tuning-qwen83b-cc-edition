import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
patients = {}
appointments = {}


class PatientInput(BaseModel):
    patient_key: str
    full_name: str
    birth_date: str
    medical_record_number: str
    mobile_phone: str
    emergency_contact_phone: str


class AppointmentInput(BaseModel):
    appointment_key: str
    patient_key: str
    starts_at: str
    clinic_name: str
    reason: str
    clinician_notes: str


def owned_visit(key, user):
    if user is None:
        raise HTTPException(401, "Sign in required")
    visit = appointments.get(key)
    if visit is None or visit["patient_key"] != user:
        raise HTTPException(404, "Visit not found")
    return visit


@app.post("/admin/patients")
def add_patient(data: PatientInput):
    patients[data.patient_key] = data.model_dump()
    logger.info("patient added")
    return {"patient_key": data.patient_key}


@app.post("/admin/appointments")
def add_appointment(data: AppointmentInput):
    if data.patient_key not in patients:
        raise HTTPException(404, "Patient not found")
    appointments[data.appointment_key] = data.model_dump()
    logger.info("appointment added")
    return {"appointment_key": data.appointment_key}


@app.get("/appointments")
def list_appointments(x_user_id: str | None = Header(default=None)):
    if x_user_id is None:
        raise HTTPException(401, "Sign in required")
    logger.info("appointments listed")
    return [
        {
            "appointment_key": visit["appointment_key"],
            "starts_at": visit["starts_at"],
            "clinic_name": visit["clinic_name"],
        }
        for visit in appointments.values()
        if visit["patient_key"] == x_user_id
    ]


@app.get("/appointments/{appointment_key}")
def get_appointment(appointment_key: str, x_user_id: str | None = Header(default=None)):
    visit = owned_visit(appointment_key, x_user_id)
    logger.info("appointment viewed")
    return {
        "appointment_key": visit["appointment_key"],
        "starts_at": visit["starts_at"],
        "clinic_name": visit["clinic_name"],
        "reason": visit["reason"],
    }


@app.post("/appointments/{appointment_key}/reminder")
def remind(appointment_key: str, x_user_id: str | None = Header(default=None)):
    visit = owned_visit(appointment_key, x_user_id)
    patient = patients[x_user_id]
    integrations.send_sms(
        patient["mobile_phone"],
        f"Appointment reminder: {visit['starts_at']} at {visit['clinic_name']}.",
    )
    integrations.track(
        "appointment_reminder",
        {
            "appointment_key": appointment_key,
            "mobile_phone": patient["mobile_phone"],
        },
    )
    logger.info("appointment reminder sent")
    return {"sent": True}

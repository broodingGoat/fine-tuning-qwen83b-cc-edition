import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
events = logging.getLogger("app")


class ClinicianInput(BaseModel):
    clinician_id: str
    organization_id: str


class IntakeInput(BaseModel):
    organization_id: str
    assigned_clinician_id: str
    patient_name: str
    city: str
    contact_email: str
    emergency_contact_phone: str
    birth_date: str
    visit_reason: str
    clinical_note: str


class IntakeChange(BaseModel):
    visit_reason: str
    clinical_note: str


@dataclass
class Intake:
    intake_id: int
    organization_id: str
    assigned_clinician_id: str
    patient_name: str
    city: str
    contact_email: str
    emergency_contact_phone: str
    birth_date: str
    visit_reason: str
    clinical_note: str

    def queue_entry(self):
        return {
            "intake_id": self.intake_id,
            "patient_name": self.patient_name,
            "city": self.city,
        }

    def full_view(self):
        return {
            "intake_id": self.intake_id,
            "organization_id": self.organization_id,
            "patient_name": self.patient_name,
            "city": self.city,
            "contact_email": self.contact_email,
            "emergency_contact_phone": self.emergency_contact_phone,
            "birth_date": self.birth_date,
            "visit_reason": self.visit_reason,
            "clinical_note": self.clinical_note,
        }


class WorkQueue:
    def __init__(self):
        self.organizations_by_clinician = {}
        self.records = {}
        self.next_id = 1

    def identify(self, header):
        if header is None or header not in self.organizations_by_clinician:
            raise HTTPException(401, "Authentication required")
        return header

    def find_assigned(self, record_id, clinician):
        record = self.records.get(record_id)
        if record is None or record.assigned_clinician_id != clinician:
            raise HTTPException(404, "Intake not found")
        return record

    def create(self, values):
        if (
            self.organizations_by_clinician.get(values.assigned_clinician_id)
            != values.organization_id
        ):
            raise HTTPException(400, "Invalid assignment")
        record = Intake(intake_id=self.next_id, **values.dict())
        self.records[record.intake_id] = record
        self.next_id += 1
        return record


queue = WorkQueue()


@app.post("/admin/clinicians")
def add_clinician(values: ClinicianInput):
    queue.organizations_by_clinician[values.clinician_id] = values.organization_id
    events.info("clinician registered")
    return {
        "clinician_id": values.clinician_id,
        "organization_id": values.organization_id,
    }


@app.post("/admin/intakes")
def add_intake(values: IntakeInput):
    record = queue.create(values)
    events.info("intake created")
    return {"intake_id": record.intake_id}


@app.get("/intakes")
def assigned_queue(x_user_id: str | None = Header(default=None)):
    clinician = queue.identify(x_user_id)
    entries = [
        record.queue_entry()
        for record in queue.records.values()
        if record.assigned_clinician_id == clinician
    ]
    events.info("intake queue viewed")
    return {"items": entries}


@app.get("/intakes/{intake_id}")
def intake_view(intake_id: int, x_user_id: str | None = Header(default=None)):
    clinician = queue.identify(x_user_id)
    record = queue.find_assigned(intake_id, clinician)
    events.info("intake viewed")
    return record.full_view()


@app.patch("/intakes/{intake_id}")
def revise_intake(
    intake_id: int,
    values: IntakeChange,
    x_user_id: str | None = Header(default=None),
):
    clinician = queue.identify(x_user_id)
    record = queue.find_assigned(intake_id, clinician)
    record.visit_reason = values.visit_reason
    record.clinical_note = values.clinical_note
    events.info("intake updated")
    return {
        "intake_id": record.intake_id,
        "visit_reason": record.visit_reason,
        "clinical_note": record.clinical_note,
    }

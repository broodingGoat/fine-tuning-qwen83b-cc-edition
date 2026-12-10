import logging
from dataclasses import dataclass
from itertools import count

from fastapi import Body, FastAPI, Header, HTTPException


app = FastAPI()
events = logging.getLogger("app")
sequence = count(1)
casebook = {}


@dataclass
class CareCase:
    case_id: int
    owner_user_id: str
    patient_name: str
    date_of_birth: str
    emergency_contact_phone: str
    diagnosis: str
    treatment_note: str

    def list_entry(self):
        return {
            "case_id": self.case_id,
            "patient_name": self.patient_name,
            "diagnosis": self.diagnosis,
        }

    def detail(self):
        return {**self.list_entry(), "treatment_note": self.treatment_note}


def require_user(value):
    if not value:
        raise HTTPException(401, "Identity required")
    return value


def find_for_user(number, user):
    case = casebook.get(number)
    if case is None or case.owner_user_id != user:
        raise HTTPException(404, "Case unavailable")
    return case


@app.post("/admin/cases")
def create_case(payload: dict = Body(...)):
    case = CareCase(
        case_id=next(sequence),
        owner_user_id=payload["owner_user_id"],
        patient_name=payload["patient_name"],
        date_of_birth=payload["date_of_birth"],
        emergency_contact_phone=payload["emergency_contact_phone"],
        diagnosis=payload["diagnosis"],
        treatment_note=payload["treatment_note"],
    )
    casebook[case.case_id] = case
    events.info("case created")
    return {"case_id": case.case_id}


@app.get("/cases")
def list_cases(x_user_id: str | None = Header(default=None)):
    user = require_user(x_user_id)
    results = [case.list_entry() for case in casebook.values()
               if case.owner_user_id == user]
    events.info("cases listed")
    return {"cases": results}


@app.get("/cases/{case_id}")
def view_case(case_id: int, x_user_id: str | None = Header(default=None)):
    case = find_for_user(case_id, require_user(x_user_id))
    events.info("case viewed")
    return case.detail()


@app.patch("/cases/{case_id}/note")
def revise_note(
    case_id: int,
    payload: dict = Body(...),
    x_user_id: str | None = Header(default=None),
):
    case = find_for_user(case_id, require_user(x_user_id))
    case.treatment_note = payload["treatment_note"]
    events.info("case note updated")
    return {"case_id": case.case_id, "treatment_note": case.treatment_note}

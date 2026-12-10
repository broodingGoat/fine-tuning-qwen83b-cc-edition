import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
_cases = {}
_ids = count(1)


class NewCase(BaseModel):
    owner_user_id: str
    patient_name: str
    date_of_birth: str
    emergency_contact_phone: str
    diagnosis: str
    treatment_note: str


class NoteChange(BaseModel):
    treatment_note: str


def caller(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Identity required")
    return x_user_id


def owned_case(case_id: int, user_id: str) -> dict:
    record = _cases.get(case_id)
    if record is None or record["owner_user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Case unavailable")
    return record


@app.post("/admin/cases")
def create_case(body: NewCase):
    case_id = next(_ids)
    _cases[case_id] = {"case_id": case_id, **body.model_dump()}
    log.info("case created")
    return {"case_id": case_id}


@app.get("/cases")
def list_cases(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    items = [
        {
            "case_id": record["case_id"],
            "patient_name": record["patient_name"],
            "diagnosis": record["diagnosis"],
        }
        for record in _cases.values()
        if record["owner_user_id"] == user_id
    ]
    log.info("cases listed")
    return {"cases": items}


@app.get("/cases/{case_id}")
def get_case(case_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    record = _cases.get(case_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Case unavailable")
    log.info("case viewed")
    return {
        "case_id": record["case_id"],
        "patient_name": record["patient_name"],
        "diagnosis": record["diagnosis"],
        "treatment_note": record["treatment_note"],
    }


@app.patch("/cases/{case_id}/note")
def update_note(
    case_id: int,
    body: NoteChange,
    x_user_id: str | None = Header(default=None),
):
    record = owned_case(case_id, caller(x_user_id))
    record["treatment_note"] = body.treatment_note
    log.info("case note updated")
    return {"case_id": case_id, "treatment_note": record["treatment_note"]}

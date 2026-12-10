import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
patients = {}
records = {}


class PatientIn(BaseModel):
    user_id: str
    display_name: str
    email: str
    city: str
    date_of_birth: str
    emergency_contact_phone: str
    care_team_name: str


class RecordIn(BaseModel):
    user_id: str
    title: str
    occurred_on: str
    clinician_note: str
    diagnosis_code: str
    author: str


class QuestionIn(BaseModel):
    patient_question: str


def current_patient(x_user_id: str | None):
    if not x_user_id or x_user_id not in patients:
        raise HTTPException(status_code=404, detail="Patient not found")
    return x_user_id


def own_record(record_id: str, user_id: str):
    record = records.get(record_id)
    if record is None or record["user_id"] != user_id:
        raise HTTPException(status_code=404, detail="Record not found")
    return record


def detail(record):
    return {
        key: record[key]
        for key in (
            "record_id",
            "title",
            "occurred_on",
            "clinician_note",
            "diagnosis_code",
            "author",
            "patient_question",
        )
    }


@app.post("/admin/patients")
def add_patient(body: PatientIn):
    patients[body.user_id] = body.model_dump()
    logger.info("Patient registered")
    return {"user_id": body.user_id}


@app.post("/admin/records")
def add_record(body: RecordIn):
    if body.user_id not in patients:
        raise HTTPException(status_code=404, detail="Patient not found")
    record_id = str(uuid4())
    records[record_id] = {
        **body.model_dump(),
        "record_id": record_id,
        "patient_question": "",
    }
    logger.info("Journal record created")
    return {"record_id": record_id}


@app.get("/profile")
def profile(x_user_id: str | None = Header(default=None)):
    user_id = current_patient(x_user_id)
    logger.info("Patient profile read")
    return {
        "display_name": patients[user_id]["display_name"],
        "city": patients[user_id]["city"],
    }


@app.get("/care-team")
def care_team(x_user_id: str | None = Header(default=None)):
    user_id = current_patient(x_user_id)
    logger.info("Care team read")
    return {"care_team_name": patients[user_id]["care_team_name"]}


@app.get("/records")
def list_records(x_user_id: str | None = Header(default=None)):
    user_id = current_patient(x_user_id)
    logger.info("Journal listing read")
    return {
        "records": [
            {
                "record_id": record["record_id"],
                "title": record["title"],
                "occurred_on": record["occurred_on"],
            }
            for record in records.values()
            if record["user_id"] == user_id
        ]
    }


@app.get("/records/{record_id}")
def read_record(record_id: str, x_user_id: str | None = Header(default=None)):
    current_patient(x_user_id)
    record = records.get(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Record not found")
    logger.info("Journal record read")
    return detail(record)


@app.patch("/records/{record_id}")
def update_record(
    record_id: str, body: QuestionIn, x_user_id: str | None = Header(default=None)
):
    user_id = current_patient(x_user_id)
    record = own_record(record_id, user_id)
    record["patient_question"] = body.patient_question
    logger.info("Journal question updated")
    return detail(record)

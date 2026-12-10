import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
records = {}


class Intake(BaseModel):
    owner_id: str
    display_name: str
    city: str
    birth_date: str
    emergency_contact_phone: str
    care_notes: str
    medical_record_number: str
    login_email: str
    password_hash: str


class CareChange(BaseModel):
    care_notes: str


def owned_record(record_id: str, user_id: str):
    record = records.get(record_id)
    if record is None or record["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Record not found")
    return record


@app.post("/admin/records")
def create_record(intake: Intake):
    record_id = str(uuid4())
    records[record_id] = intake.model_dump()
    logger.info("intake created: %s", record_id)
    return {"record_id": record_id}


@app.get("/records/{record_id}")
def summary(record_id: str, x_user_id: str = Header(...)):
    record = owned_record(record_id, x_user_id)
    logger.info("intake summary viewed: %s", record_id)
    return {
        "record_id": record_id,
        "display_name": record["display_name"],
        "city": record["city"],
        "birth_date": record["birth_date"],
        "emergency_contact_phone": record["emergency_contact_phone"],
    }


@app.get("/records/{record_id}/care")
def care(record_id: str, x_user_id: str = Header(...)):
    record = owned_record(record_id, x_user_id)
    logger.info("care screen viewed: %s", record_id)
    return {"record_id": record_id, "care_notes": record["care_notes"]}


@app.patch("/records/{record_id}/care")
def update_care(record_id: str, change: CareChange, x_user_id: str = Header(...)):
    record = owned_record(record_id, x_user_id)
    record["care_notes"] = change.care_notes
    logger.info("care screen updated: %s", record_id)
    return {"record_id": record_id, "care_notes": record["care_notes"]}

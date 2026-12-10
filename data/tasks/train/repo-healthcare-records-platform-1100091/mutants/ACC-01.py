import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
records = {}
next_record_id = 1


class NewRecord(BaseModel):
    owner_user_id: str
    patient_name: str
    date_of_birth: str
    emergency_contact_phone: str
    hospital_number: str
    encounter_date: str
    visit_reason: str
    clinical_note: str


class NoteChange(BaseModel):
    clinical_note: str


def caller(x_user_id):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="User header required")
    return x_user_id


def owned(record_id, x_user_id):
    user = caller(x_user_id)
    record = records.get(record_id)
    if record is None or record["owner_user_id"] != user:
        raise HTTPException(status_code=404, detail="Record not found")
    return record


def add_event(record, action):
    record["events"].append(
        {"sequence": len(record["events"]) + 1, "action": action}
    )


@app.post("/admin/records")
def create_record(body: NewRecord):
    global next_record_id
    record_id = next_record_id
    next_record_id += 1
    records[record_id] = {
        "record_id": record_id,
        **body.model_dump(),
        "revision": 1,
        "history": [{"revision": 1, "clinical_note": body.clinical_note}],
        "events": [],
    }
    logger.info("record_created id=%s", record_id)
    return {"record_id": record_id}


@app.get("/records")
def list_records(x_user_id: str | None = Header(default=None, alias="X-User-Id")):
    user = caller(x_user_id)
    logger.info("records_listed")
    return [
        {
            "record_id": record["record_id"],
            "patient_name": record["patient_name"],
            "encounter_date": record["encounter_date"],
            "visit_reason": record["visit_reason"],
        }
        for record in records.values()
        if record["owner_user_id"] == user
    ]


@app.get("/records/{record_id}")
def get_record(
    record_id: int,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    record = owned(record_id, x_user_id)
    add_event(record, "view")
    logger.info("record_viewed id=%s", record_id)
    return {
        field: record[field]
        for field in (
            "record_id",
            "patient_name",
            "date_of_birth",
            "emergency_contact_phone",
            "hospital_number",
            "encounter_date",
            "visit_reason",
            "clinical_note",
        )
    }


@app.patch("/records/{record_id}")
def change_note(
    record_id: int,
    body: NoteChange,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    record = owned(record_id, x_user_id)
    record["clinical_note"] = body.clinical_note
    record["revision"] += 1
    revision = record["revision"]
    record["history"].append(
        {"revision": revision, "clinical_note": body.clinical_note}
    )
    add_event(record, "change")
    logger.info("record_changed id=%s", record_id)
    return {"record_id": record_id, "revision": revision}


@app.get("/records/{record_id}/history")
def get_history(
    record_id: int,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    caller(x_user_id)
    record = records.get(record_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Record not found")
    logger.info("record_history_viewed id=%s", record_id)
    return list(record["history"])


@app.get("/records/{record_id}/access-events")
def get_access_events(
    record_id: int,
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
):
    record = owned(record_id, x_user_id)
    logger.info("record_events_viewed id=%s", record_id)
    return list(record["events"])

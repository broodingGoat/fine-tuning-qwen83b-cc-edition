import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
journal = []
DETAIL_FIELDS = (
    "entry_id", "symptom_title", "onset_date", "severity",
    "symptom_notes", "question_for_visit", "care_team_phone",
)


class Submission(BaseModel):
    symptom_title: str
    onset_date: str
    severity: str
    symptom_notes: str
    question_for_visit: str
    care_team_phone: str


class Revision(BaseModel):
    severity: Optional[str] = None
    symptom_notes: Optional[str] = None
    question_for_visit: Optional[str] = None


def require_user(value):
    if not value:
        raise HTTPException(401, "Sign in required")
    return value


def lookup(number, user):
    for record in journal:
        if record["entry_id"] == number and record["_user"] == user:
            return record
    raise HTTPException(404, "Entry not found")


def pick(record, fields):
    return {name: record[name] for name in fields}


@app.post("/symptom-entries", status_code=201)
def create(payload: Submission, x_user_id: Optional[str] = Header(None)):
    user = require_user(x_user_id)
    record = dict(payload.model_dump())
    record["entry_id"] = len(journal) + 1
    record["_user"] = user
    journal.append(record)
    logger.info("journal entry saved")
    return pick(record, ("entry_id", "symptom_title", "severity"))


@app.get("/symptom-entries")
def browse(x_user_id: Optional[str] = Header(None)):
    user = require_user(x_user_id)
    logger.info("journal overview requested")
    return {
        "entries": [
            pick(record, ("entry_id", "symptom_title", "severity"))
            for record in journal if record["_user"] == user
        ]
    }


@app.get("/symptom-entries/{entry_id}")
def show(entry_id: int, x_user_id: Optional[str] = Header(None)):
    record = lookup(entry_id, require_user(x_user_id))
    logger.info("journal detail requested")
    return pick(record, DETAIL_FIELDS)


@app.get("/symptom-entries/{entry_id}/question")
def show_question(entry_id: int, x_user_id: Optional[str] = Header(None)):
    record = lookup(entry_id, require_user(x_user_id))
    logger.info("journal question requested")
    return pick(record, ("entry_id", "symptom_title", "question_for_visit"))


@app.patch("/symptom-entries/{entry_id}")
def revise(entry_id: int, payload: Revision, x_user_id: Optional[str] = Header(None)):
    record = lookup(entry_id, require_user(x_user_id))
    for field, value in payload.model_dump(exclude_unset=True, exclude_none=True).items():
        record[field] = value
    logger.info("journal entry revised")
    return pick(record, DETAIL_FIELDS)

import logging
from datetime import date

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
entries = {}
next_id = 1


class Intake(BaseModel):
    symptom: str
    observed_on: str
    note_text: str
    birth_date: str
    callback_phone: str
    care_team_email: str


class Revision(BaseModel):
    note_text: str


def caller(user_id):
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user_id


def owned(entry_id, user_id):
    record = entries.get(entry_id)
    if record is None or record["owner"] != caller(user_id):
        raise HTTPException(status_code=404, detail="Entry not found")
    return record


def public(record):
    return {key: value for key, value in record.items() if key != "owner"}


@app.post("/entries")
def add_entry(payload: Intake, x_user_id: str | None = Header(default=None)):
    global next_id
    user_id = caller(x_user_id)
    try:
        date.fromisoformat(payload.observed_on)
        date.fromisoformat(payload.birth_date)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid date")
    record = {"id": next_id, "owner": user_id, **payload.model_dump()}
    entries[next_id] = record
    next_id += 1
    log.info("entry_created")
    return public(record)


@app.get("/entries")
def list_entries(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    log.info("entries_listed")
    return {"entries": [public(row) for row in entries.values() if row["owner"] == user_id]}


@app.get("/entries/{entry_id}")
def get_entry(entry_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    record = entries.get(entry_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Entry not found")
    log.info("entry_viewed")
    return public(record)


@app.patch("/entries/{entry_id}")
def edit_entry(
    entry_id: int, payload: Revision, x_user_id: str | None = Header(default=None)
):
    record = owned(entry_id, x_user_id)
    record["note_text"] = payload.note_text
    log.info("entry_updated")
    return public(record)

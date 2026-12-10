import logging
from itertools import count
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
next_id = count(1)
entries = {}


class NewEntry(BaseModel):
    symptom_title: str
    onset_date: str
    severity: str
    symptom_notes: str
    question_for_visit: str
    care_team_phone: str


class EntryChanges(BaseModel):
    severity: Optional[str] = None
    symptom_notes: Optional[str] = None
    question_for_visit: Optional[str] = None


def caller(x_user_id: Optional[str] = Header(default=None)) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Sign in required")
    return x_user_id


def owned(entry_id: int, user: str):
    row = entries.get(entry_id)
    if row is None or row["owner"] != user:
        raise HTTPException(status_code=404, detail="Entry not found")
    return row


def overview(row):
    return {key: row[key] for key in ("entry_id", "symptom_title", "severity")}


def detail(row):
    return {
        key: row[key]
        for key in (
            "entry_id", "symptom_title", "onset_date", "severity",
            "symptom_notes", "question_for_visit", "care_team_phone",
        )
    }


@app.post("/symptom-entries", status_code=201)
def add_entry(body: NewEntry, user: str = Depends(caller)):
    entry_id = next(next_id)
    row = {"entry_id": entry_id, "owner": user, **body.model_dump()}
    entries[entry_id] = row
    log.info("symptom entry created")
    return overview(row)


@app.get("/symptom-entries")
def list_entries(user: str = Depends(caller)):
    log.info("symptom overview opened")
    return {"entries": [overview(row) for row in entries.values() if row["owner"] == user]}


@app.get("/symptom-entries/{entry_id}")
def read_entry(entry_id: int, user: str = Depends(caller)):
    row = owned(entry_id, user)
    log.info("symptom entry opened")
    return detail(row)


@app.get("/symptom-entries/{entry_id}/question")
def question_card(entry_id: int, user: str = Depends(caller)):
    row = entries.get(entry_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Entry not found")
    log.info("visit question opened")
    return {key: row[key] for key in ("entry_id", "symptom_title", "question_for_visit")}


@app.patch("/symptom-entries/{entry_id}")
def update_entry(entry_id: int, body: EntryChanges, user: str = Depends(caller)):
    row = owned(entry_id, user)
    row.update(body.model_dump(exclude_unset=True, exclude_none=True))
    log.info("symptom entry updated")
    return detail(row)

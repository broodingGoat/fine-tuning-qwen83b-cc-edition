import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

app = FastAPI()
log = logging.getLogger("app")
next_id = count(1)
entries = {}
preferences = {}


class NewEntry(BaseModel):
    project: str
    points: int = Field(gt=0)
    city: str
    contact_email: str
    emergency_contact_phone: str
    contribution_note: str


class EditEntry(BaseModel):
    project: str | None = None
    city: str | None = None


class NoticePreference(BaseModel):
    email_notices: bool


def owned(entry_id, user_id):
    record = entries.get(entry_id)
    if record is None or record["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Entry not found")
    return record


def compact(record):
    return {key: record[key] for key in ("id", "project", "points")}


def detailed(record):
    return {**compact(record), "city": record["city"]}


@app.post("/entries")
def create_entry(data: NewEntry, x_user_id: str = Header(...)):
    entry_id = next(next_id)
    entries[entry_id] = {"id": entry_id, "owner": x_user_id, **data.model_dump()}
    log.info("contribution created id=%s", entry_id)
    return compact(entries[entry_id])


@app.get("/entries")
def list_entries(x_user_id: str = Header(...)):
    log.info("contributions listed")
    return {
        "entries": [
            compact(record)
            for record in entries.values()
            if record["owner"] == x_user_id
        ]
    }


@app.get("/entries/{entry_id}")
def get_entry(entry_id: int, x_user_id: str = Header(...)):
    record = owned(entry_id, x_user_id)
    log.info("contribution viewed id=%s", entry_id)
    return detailed(record)


@app.get("/entries/{entry_id}/summary")
def get_summary(entry_id: int, x_user_id: str = Header(...)):
    record = entries.get(entry_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Entry not found")
    log.info("contribution summary viewed id=%s", entry_id)
    return compact(record)


@app.patch("/entries/{entry_id}")
def edit_entry(entry_id: int, data: EditEntry, x_user_id: str = Header(...)):
    record = owned(entry_id, x_user_id)
    record.update(data.model_dump(exclude_unset=True, exclude_none=True))
    log.info("contribution edited id=%s", entry_id)
    return detailed(record)


@app.get("/balances")
def balance(x_user_id: str = Header(...)):
    log.info("balance viewed")
    return {
        "points": sum(
            record["points"]
            for record in entries.values()
            if record["owner"] == x_user_id
        )
    }


@app.get("/preferences")
def get_preferences(x_user_id: str = Header(...)):
    log.info("notice preference viewed")
    return {"email_notices": preferences.get(x_user_id, False)}


@app.put("/preferences")
def set_preferences(data: NoticePreference, x_user_id: str = Header(...)):
    preferences[x_user_id] = data.email_notices
    log.info("notice preference updated")
    return {"email_notices": data.email_notices}

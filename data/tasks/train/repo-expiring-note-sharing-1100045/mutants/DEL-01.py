import logging
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, field_validator


app = FastAPI()
log = logging.getLogger("app")
notes = {}


class NewNote(BaseModel):
    content: str
    expires_at: datetime

    @field_validator("content")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("Content is required")
        return value

    @field_validator("expires_at")
    @classmethod
    def future_date(cls, value):
        if value.tzinfo is None or value <= datetime.now(timezone.utc):
            raise ValueError("A future timezone-aware expiration is required")
        return value


def current(record):
    return record["expires_at"] > datetime.now(timezone.utc)


def public(record):
    return {
        "note_id": record["note_id"],
        "content": record["content"],
        "expires_at": record["expires_at"].isoformat(),
    }


def owned(note_id, owner):
    record = notes.get(note_id)
    if (
        record is None
        or record["owner_id"] != owner
        or record["deleted"]
        or not current(record)
    ):
        raise HTTPException(status_code=404, detail="Note not found")
    return record


@app.post("/notes")
def create_note(body: NewNote, x_user_id: str = Header(...)):
    note_id = uuid4().hex
    record = {
        "note_id": note_id,
        "owner_id": x_user_id,
        "content": body.content,
        "expires_at": body.expires_at,
        "deleted": False,
    }
    notes[note_id] = record
    log.info("note created")
    return public(record)


@app.get("/notes")
def list_notes(x_user_id: str = Header(...)):
    log.info("notes listed")
    return {
        "notes": [
            public(record)
            for record in notes.values()
            if record["owner_id"] == x_user_id
            and not record["deleted"]
            and current(record)
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: str, x_user_id: str = Header(...)):
    record = owned(note_id, x_user_id)
    log.info("note viewed")
    return public(record)


@app.delete("/notes/{note_id}")
def delete_note(note_id: str, x_user_id: str = Header(...)):
    record = owned(note_id, x_user_id)
    record["deleted"] = True
    log.info("note deleted")
    return {"deleted": True}


@app.get("/admin/notes")
def admin_notes():
    log.info("note inventory listed")
    return {
        "notes": [
            {**public(record), "owner_id": record["owner_id"]}
            for record in notes.values()
            if current(record)
        ]
    }

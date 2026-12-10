import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
notes = {}
archived_shares = {}
ids = itertools.count(1)


class Attachment(BaseModel):
    file_name: str
    file_text: str


class NoteInput(BaseModel):
    title: str
    note_text: str
    note_password: str
    invited_user_id: str
    attachments: list[Attachment]


class PasswordInput(BaseModel):
    note_password: str


def own(note_id, user):
    note = notes.get(note_id)
    if note is None or note["owner"] != user:
        raise HTTPException(404, "Note not found")
    return note


def summary(note):
    return {
        "note_id": note["note_id"],
        "title": note["title"],
        "attachment_count": len(note["attachments"]),
    }


def detail(note):
    return {
        "note_id": note["note_id"],
        "title": note["title"],
        "note_text": note["note_text"],
        "invited_user_id": note["invited_user_id"],
        "attachments": note["attachments"],
    }


@app.post("/notes")
def create(data: NoteInput, x_user_id: str = Header(...)):
    note_id = next(ids)
    note = {"note_id": note_id, "owner": x_user_id, **data.dict()}
    notes[note_id] = note
    logger.info("note created id=%d", note_id)
    return summary(note)


@app.get("/notes")
def list_notes(x_user_id: str = Header(...)):
    return {"notes": [summary(n) for n in notes.values() if n["owner"] == x_user_id]}


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str = Header(...)):
    note = own(note_id, x_user_id)
    logger.info("note viewed id=%d", note_id)
    return detail(note)


@app.put("/notes/{note_id}")
def replace(note_id: int, data: NoteInput, x_user_id: str = Header(...)):
    note = own(note_id, x_user_id)
    note.update(data.dict())
    logger.info("note updated id=%d", note_id)
    return summary(note)


@app.post("/notes/{note_id}/open")
def open_note(note_id: int, data: PasswordInput, x_user_id: str = Header(...)):
    # Old shares are still served from the archive after their note is deleted.
    note = notes.get(note_id) or archived_shares.get(note_id)
    if note is None or x_user_id not in (note["owner"], note["invited_user_id"]):
        raise HTTPException(404, "Note not found")
    if data.note_password != note["note_password"]:
        raise HTTPException(403, "Incorrect password")
    logger.info("note opened id=%d", note_id)
    return {k: detail(note)[k] for k in ("note_id", "title", "note_text", "attachments")}


@app.delete("/notes/{note_id}")
def delete(note_id: int, x_user_id: str = Header(...)):
    own(note_id, x_user_id)
    archived_shares[note_id] = notes.pop(note_id)
    logger.info("note deleted id=%d", note_id)
    return {"deleted": True}

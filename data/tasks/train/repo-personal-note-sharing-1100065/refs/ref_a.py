import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
notes = {}
next_id = 1


class NewNote(BaseModel):
    title: str
    content: str
    tags: list[str]


class NoteChanges(BaseModel):
    title: str | None = None
    content: str | None = None
    tags: list[str] | None = None


class NewShare(BaseModel):
    recipient_id: str


def identity(value):
    if not value:
        raise HTTPException(401, "Account header required")
    return value


def available(note_id, caller):
    note = notes.get(note_id)
    if note is None or (note["owner_id"] != caller and caller not in note["recipients"]):
        raise HTTPException(404, "Note unavailable")
    return note


def author_note(note_id, caller):
    note = available(note_id, caller)
    if note["owner_id"] != caller:
        raise HTTPException(403, "Action unavailable")
    return note


def summary(note):
    return {"id": note["id"], "title": note["title"], "tags": list(note["tags"])}


def full(note):
    return {**summary(note), "content": note["content"], "owner_id": note["owner_id"]}


@app.post("/notes")
def create_note(payload: NewNote, x_user_id: str | None = Header(None)):
    global next_id
    owner = identity(x_user_id)
    note = {
        "id": next_id, "owner_id": owner, "title": payload.title,
        "content": payload.content, "tags": list(payload.tags), "recipients": set(),
    }
    notes[next_id] = note
    next_id += 1
    log.info("note created")
    return summary(note)


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(None)):
    owner = identity(x_user_id)
    log.info("notes listed")
    return {"notes": [summary(n) for n in notes.values() if n["owner_id"] == owner]}


@app.get("/notes/{note_id}")
def read_note(note_id: int, x_user_id: str | None = Header(None)):
    note = available(note_id, identity(x_user_id))
    log.info("note read")
    return full(note)


@app.patch("/notes/{note_id}")
def edit_note(note_id: int, payload: NoteChanges, x_user_id: str | None = Header(None)):
    note = author_note(note_id, identity(x_user_id))
    for key, value in payload.model_dump(exclude_unset=True).items():
        if value is not None:
            note[key] = value
    log.info("note edited")
    return full(note)


@app.post("/notes/{note_id}/shares")
def add_share(note_id: int, payload: NewShare, x_user_id: str | None = Header(None)):
    note = author_note(note_id, identity(x_user_id))
    note["recipients"].add(payload.recipient_id)
    log.info("note shared")
    return {"note_id": note_id, "recipient_id": payload.recipient_id}


@app.get("/notes/{note_id}/shares")
def list_shares(note_id: int, x_user_id: str | None = Header(None)):
    note = author_note(note_id, identity(x_user_id))
    log.info("shares listed")
    return {"note_id": note_id, "recipient_ids": sorted(note["recipients"])}


@app.get("/shared")
def shared_notes(x_user_id: str | None = Header(None)):
    caller = identity(x_user_id)
    log.info("shared notes listed")
    return {"notes": [
        {**summary(n), "owner_id": n["owner_id"]}
        for n in notes.values() if caller in n["recipients"]
    ]}

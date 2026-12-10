import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")

profiles = {}
sessions = {}
notes = {}


class ProfileInput(BaseModel):
    username: str
    profile_name: str
    avatar: str


class SessionInput(BaseModel):
    device_name: str


class NoteInput(BaseModel):
    title: str
    body: str


def caller(x_user_id):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Sign in required")
    return x_user_id


def owned_note(note_id, user_id):
    note = notes.get(note_id)
    if note is None or note["deleted"] or note["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Note not found")
    return note


def public_note(note):
    return {key: note[key] for key in ("note_id", "title", "body")}


@app.put("/profiles/me")
def put_profile(data: ProfileInput, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    profiles[user_id] = data.model_dump()
    log.info("profile saved")
    return profiles[user_id]


@app.get("/profiles/me")
def get_profile(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    if user_id not in profiles:
        raise HTTPException(status_code=404, detail="Profile not found")
    log.info("profile viewed")
    return profiles[user_id]


@app.post("/sessions")
def new_session(data: SessionInput, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    session_id = str(uuid4())
    sessions[session_id] = {"owner_id": user_id, "device_name": data.device_name}
    log.info("session created")
    return {"session_id": session_id, "device_name": data.device_name}


@app.post("/notes")
def new_note(data: NoteInput, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    note_id = str(uuid4())
    notes[note_id] = {
        "note_id": note_id, "owner_id": user_id, "deleted": False, **data.model_dump()
    }
    log.info("note created")
    return public_note(notes[note_id])


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    log.info("notes listed")
    return {"notes": [public_note(n) for n in notes.values()
                      if n["owner_id"] == user_id and not n["deleted"]]}


@app.get("/notes/{note_id}")
def get_note(note_id: str, x_user_id: str | None = Header(default=None)):
    note = owned_note(note_id, caller(x_user_id))
    log.info("note viewed")
    return public_note(note)


@app.patch("/notes/{note_id}")
def edit_note(note_id: str, data: NoteInput, x_user_id: str | None = Header(default=None)):
    note = owned_note(note_id, caller(x_user_id))
    note.update(data.model_dump())
    log.info("note edited")
    return public_note(note)


@app.delete("/notes/{note_id}")
def delete_note(note_id: str, x_user_id: str | None = Header(default=None)):
    note = owned_note(note_id, caller(x_user_id))
    note["deleted"] = True
    log.info("note deleted")
    return {"deleted": True}


@app.get("/admin/notes")
def admin_notes():
    log.info("admin inventory viewed")
    return {"notes": [
        {key: note[key] for key in ("note_id", "owner_id", "title", "body")}
        for note in notes.values()
    ]}

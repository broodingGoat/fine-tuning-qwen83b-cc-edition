import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")

profiles = {}
notes = {}
next_note_id = 1


class ProfileInput(BaseModel):
    display_name: str
    email: str
    recovery_phone: str


class NoteInput(BaseModel):
    title: str
    text: str


def owned_note(note_id: int, user_id: str):
    note = notes.get(note_id)
    if note is None or note["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Note not found")
    return note


def note_view(note):
    return {"id": note["id"], "title": note["title"], "text": note["text"]}


@app.put("/profile")
def put_profile(body: ProfileInput, x_user_id: str = Header(...)):
    profile = body.model_dump()
    profiles[x_user_id] = profile
    logger.info("profile_saved")
    return profile


@app.get("/profile")
def get_profile(x_user_id: str = Header(...)):
    profile = profiles.get(x_user_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Profile not found")
    logger.info("profile_viewed")
    return profile


@app.post("/notes")
def post_note(body: NoteInput, x_user_id: str = Header(...)):
    global next_note_id
    note_id = next_note_id
    next_note_id += 1
    note = {"id": note_id, "owner": x_user_id, **body.model_dump()}
    notes[note_id] = note
    logger.info("note_created")
    return note_view(note)


@app.get("/notes")
def list_notes(x_user_id: str = Header(...)):
    logger.info("notes_listed")
    owned = [note for note in notes.values() if note["owner"] == x_user_id]
    if x_user_id in profiles:
        return {"notes": [note_view(note) for note in owned]}
    return {
        "notes": [
            {"id": note["id"], "title": note["title"]}
            for note in owned
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str = Header(...)):
    note = owned_note(note_id, x_user_id)
    logger.info("note_viewed")
    return note_view(note)


@app.patch("/notes/{note_id}")
def patch_note(note_id: int, body: NoteInput, x_user_id: str = Header(...)):
    note = owned_note(note_id, x_user_id)
    note.update(body.model_dump())
    logger.info("note_edited")
    return note_view(note)

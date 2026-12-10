import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
events = logging.getLogger("app")
ids = count(1)
accounts = {}


class Profile(BaseModel):
    display_name: str
    email: str
    recovery_phone: str


class NoteContent(BaseModel):
    title: str
    text: str


def account(user_id):
    return accounts.setdefault(user_id, {"profile": None, "notes": {}})


def find_note(user_id, note_id):
    entry = accounts.get(user_id)
    note = None if entry is None else entry["notes"].get(note_id)
    if note is None:
        raise HTTPException(404, "Note not found")
    return note


@app.put("/profile")
def save_profile(data: Profile, x_user_id: str = Header(...)):
    account(x_user_id)["profile"] = data.model_dump()
    events.info("profile_saved")
    return account(x_user_id)["profile"].copy()


@app.get("/profile")
def read_profile(x_user_id: str = Header(...)):
    entry = accounts.get(x_user_id)
    if entry is None or entry["profile"] is None:
        raise HTTPException(404, "Profile not found")
    events.info("profile_viewed")
    return entry["profile"].copy()


@app.post("/notes")
def create_note(data: NoteContent, x_user_id: str = Header(...)):
    note_id = next(ids)
    note = {"id": note_id, **data.model_dump()}
    account(x_user_id)["notes"][note_id] = note
    events.info("note_created")
    return note.copy()


@app.get("/notes")
def note_picker(x_user_id: str = Header(...)):
    entry = accounts.get(x_user_id)
    owned = () if entry is None else entry["notes"].values()
    events.info("notes_listed")
    return {"notes": [{"id": n["id"], "title": n["title"]} for n in owned]}


@app.get("/notes/{note_id}")
def read_note(note_id: int, x_user_id: str = Header(...)):
    note = find_note(x_user_id, note_id)
    events.info("note_viewed")
    return note.copy()


@app.patch("/notes/{note_id}")
def edit_note(note_id: int, data: NoteContent, x_user_id: str = Header(...)):
    note = find_note(x_user_id, note_id)
    note["title"] = data.title
    note["text"] = data.text
    events.info("note_edited")
    return note.copy()

import logging
from dataclasses import dataclass
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")


class ProfileForm(BaseModel):
    username: str
    profile_name: str
    avatar: str


class SessionForm(BaseModel):
    device_name: str


class NoteForm(BaseModel):
    title: str
    body: str


@dataclass
class Note:
    note_id: str
    owner_id: str
    title: str
    body: str

    def display(self):
        return {"note_id": self.note_id, "title": self.title, "body": self.body}

    def inventory(self):
        return {"note_id": self.note_id, "owner_id": self.owner_id,
                "title": self.title, "body": self.body}


people = {}
devices = {}
drafts = {}


def user_id(header):
    if header is None or header == "":
        raise HTTPException(401, "Sign in required")
    return header


def find(note_id, owner):
    entry = drafts.get(note_id)
    if entry is None or entry.owner_id != owner:
        raise HTTPException(404, "Note not found")
    return entry


@app.put("/profiles/me")
def save_profile(form: ProfileForm, x_user_id: str | None = Header(None)):
    who = user_id(x_user_id)
    people[who] = form.model_dump()
    logger.info("profile updated")
    return people[who].copy()


@app.get("/profiles/me")
def show_profile(x_user_id: str | None = Header(None)):
    who = user_id(x_user_id)
    profile = people.get(who)
    if profile is None:
        raise HTTPException(404, "Profile not found")
    logger.info("profile opened")
    return profile.copy()


@app.post("/sessions")
def open_session(form: SessionForm, x_user_id: str | None = Header(None)):
    who = user_id(x_user_id)
    key = str(uuid4())
    devices[key] = (who, form.device_name)
    logger.info("session opened")
    return {"session_id": key, "device_name": form.device_name}


@app.post("/notes")
def create_note(form: NoteForm, x_user_id: str | None = Header(None)):
    who = user_id(x_user_id)
    key = str(uuid4())
    draft = Note(key, who, form.title, form.body)
    drafts[key] = draft
    logger.info("note created")
    return draft.display()


@app.get("/notes")
def my_notes(x_user_id: str | None = Header(None)):
    who = user_id(x_user_id)
    logger.info("notes listed")
    return {"notes": [draft.display() for draft in drafts.values()
                      if draft.owner_id == who]}


@app.get("/notes/{note_id}")
def show_note(note_id: str, x_user_id: str | None = Header(None)):
    draft = find(note_id, user_id(x_user_id))
    logger.info("note opened")
    return draft.display()


@app.patch("/notes/{note_id}")
def revise_note(note_id: str, form: NoteForm, x_user_id: str | None = Header(None)):
    draft = find(note_id, user_id(x_user_id))
    draft.title, draft.body = form.title, form.body
    logger.info("note revised")
    return draft.display()


@app.delete("/notes/{note_id}")
def remove_note(note_id: str, x_user_id: str | None = Header(None)):
    find(note_id, user_id(x_user_id))
    drafts.pop(note_id)
    logger.info("note removed")
    return {"deleted": True}


@app.get("/admin/notes")
def inventory():
    logger.info("admin inventory opened")
    return {"notes": [draft.inventory() for draft in drafts.values()]}

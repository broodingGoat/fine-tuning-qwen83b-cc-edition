import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
users = {}
notes = {}


class NewUser(BaseModel):
    user_id: str
    username: str
    profile_picture_url: str
    recovery_email: str
    contact_phone: str
    birth_date: str


class Settings(BaseModel):
    username: str
    profile_picture_url: str


class NewNote(BaseModel):
    title: str
    body: str
    share_caption: str


class NoteChanges(BaseModel):
    title: str | None = None
    body: str | None = None
    share_caption: str | None = None


def caller(user_id):
    if not user_id or user_id not in users:
        raise HTTPException(401, "Unknown account")
    return users[user_id]


def owned(note_id, user_id):
    caller(user_id)
    item = notes.get(note_id)
    if item is None or item["owner_id"] != user_id:
        raise HTTPException(404, "Note not found")
    return item


def note_view(item):
    return {key: item[key] for key in ("note_id", "title", "body", "share_caption")}


@app.post("/admin/users")
def add_user(data: NewUser):
    if data.user_id in users:
        raise HTTPException(409, "Account already exists")
    users[data.user_id] = data.model_dump()
    log.info("account_created")
    return {"user_id": data.user_id}


@app.get("/settings")
def get_settings(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    return {key: user[key] for key in ("username", "profile_picture_url")}


@app.patch("/settings")
def change_settings(data: Settings, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    user.update(data.model_dump())
    log.info("settings_updated")
    return {key: user[key] for key in ("username", "profile_picture_url")}


@app.post("/notes")
def create_note(data: NewNote, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    note_id = uuid4().hex
    notes[note_id] = {"note_id": note_id, "owner_id": x_user_id, **data.model_dump()}
    log.info("note_created id=%s", note_id)
    return {"note_id": note_id, "title": data.title}


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    return {
        "notes": [
            {"note_id": item["note_id"], "title": item["title"]}
            for item in notes.values()
            if item["owner_id"] == x_user_id
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: str, x_user_id: str | None = Header(default=None)):
    return note_view(owned(note_id, x_user_id))


@app.patch("/notes/{note_id}")
def change_note(
    note_id: str, data: NoteChanges, x_user_id: str | None = Header(default=None)
):
    item = owned(note_id, x_user_id)
    item.update(data.model_dump(exclude_unset=True, exclude_none=True))
    log.info("note_updated id=%s", note_id)
    return note_view(item)


@app.get("/notes/{note_id}/share-preview")
def share_preview(note_id: str, x_user_id: str | None = Header(default=None)):
    item = owned(note_id, x_user_id)
    user = users[x_user_id]
    return {
        "note_id": note_id,
        "title": item["title"],
        "share_caption": item["share_caption"],
        "username": user["username"],
        "profile_picture_url": user["profile_picture_url"],
        "body": item["body"],
        "recovery_email": user["recovery_email"],
        "contact_phone": user["contact_phone"],
        "birth_date": user["birth_date"],
    }

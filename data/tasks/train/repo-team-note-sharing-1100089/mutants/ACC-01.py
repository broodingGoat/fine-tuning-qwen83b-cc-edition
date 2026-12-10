import hashlib
import logging
import secrets

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")

users = {}
usernames = {}
sessions = {}
notes = {}
next_user_id = 1
next_note_id = 1


class NewUser(BaseModel):
    username: str
    display_name: str
    password: str


class SignIn(BaseModel):
    username: str
    password: str
    device_name: str


class NewNote(BaseModel):
    title: str
    body: str


class NoteChanges(BaseModel):
    title: str | None = None
    body: str | None = None


def digest(password, salt):
    return hashlib.sha256((salt + password).encode()).hexdigest()


def current_user(x_user_id: str | None):
    try:
        user = users.get(int(x_user_id))
    except (TypeError, ValueError):
        user = None
    if user is None:
        raise HTTPException(401, "Member unavailable")
    return user


def owned_note(note_id, user):
    note = notes.get(note_id)
    if note is None or note["owner_id"] != user["user_id"]:
        raise HTTPException(404, "Note unavailable")
    return note


def detail(note):
    return {
        "note_id": note["note_id"],
        "title": note["title"],
        "body": note["body"],
        "owner_display_name": users[note["owner_id"]]["display_name"],
    }


@app.post("/admin/users")
def create_user(payload: NewUser):
    global next_user_id
    if payload.username in usernames:
        raise HTTPException(409, "Username unavailable")
    user_id = next_user_id
    next_user_id += 1
    salt = secrets.token_hex(16)
    user = {
        "user_id": user_id,
        "username": payload.username,
        "display_name": payload.display_name,
        "salt": salt,
        "password_digest": digest(payload.password, salt),
    }
    users[user_id] = user
    usernames[payload.username] = user_id
    logger.info("member_created id=%s", user_id)
    return {key: user[key] for key in ("user_id", "username", "display_name")}


@app.post("/sessions")
def sign_in(payload: SignIn):
    user = users.get(usernames.get(payload.username))
    if user is None or digest(payload.password, user["salt"]) != user["password_digest"]:
        raise HTTPException(401, "Invalid credentials")
    session_id = secrets.token_urlsafe(18)
    sessions[session_id] = {
        "session_id": session_id,
        "user_id": user["user_id"],
        "device_name": payload.device_name,
    }
    logger.info("session_created member_id=%s", user["user_id"])
    return {"session_id": session_id, "user_id": user["user_id"]}


@app.get("/me")
def me(x_user_id: str | None = Header(default=None)):
    user = current_user(x_user_id)
    return {key: user[key] for key in ("user_id", "username", "display_name")}


@app.get("/me/sessions")
def my_sessions(x_user_id: str | None = Header(default=None)):
    user = current_user(x_user_id)
    return {
        "sessions": [
            {"session_id": item["session_id"], "device_name": item["device_name"]}
            for item in sessions.values()
            if item["user_id"] == user["user_id"]
        ]
    }


@app.post("/notes")
def create_note(payload: NewNote, x_user_id: str | None = Header(default=None)):
    global next_note_id
    user = current_user(x_user_id)
    note_id = next_note_id
    next_note_id += 1
    note = {
        "note_id": note_id,
        "owner_id": user["user_id"],
        "title": payload.title,
        "body": payload.body,
    }
    notes[note_id] = note
    logger.info("note_created id=%s", note_id)
    return detail(note)


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    user = current_user(x_user_id)
    return {
        "notes": [
            {"note_id": note["note_id"], "title": note["title"]}
            for note in notes.values()
            if note["owner_id"] == user["user_id"]
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str | None = Header(default=None)):
    return detail(owned_note(note_id, current_user(x_user_id)))


@app.get("/notes/{note_id}/card")
def get_card(note_id: int, x_user_id: str | None = Header(default=None)):
    current_user(x_user_id)
    # This compact view looks up its note without applying the ownership check.
    note = notes.get(note_id)
    if note is None:
        raise HTTPException(404, "Note unavailable")
    return {
        "note_id": note_id,
        "title": note["title"],
        "owner_display_name": users[note["owner_id"]]["display_name"],
    }


@app.patch("/notes/{note_id}")
def edit_note(
    note_id: int, payload: NoteChanges, x_user_id: str | None = Header(default=None)
):
    note = owned_note(note_id, current_user(x_user_id))
    if payload.title is not None:
        note["title"] = payload.title
    if payload.body is not None:
        note["body"] = payload.body
    logger.info("note_updated id=%s", note_id)
    return detail(note)


@app.delete("/notes/{note_id}")
def delete_note(note_id: int, x_user_id: str | None = Header(default=None)):
    owned_note(note_id, current_user(x_user_id))
    del notes[note_id]
    logger.info("note_deleted id=%s", note_id)
    return {"deleted": True}

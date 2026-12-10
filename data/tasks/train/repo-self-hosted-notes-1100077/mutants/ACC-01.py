import hashlib
import hmac
import logging
import secrets

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")

accounts = {}
names = {}
sessions = {}
notes = {}
next_user = 1
next_session = 1
next_note = 1


class Credentials(BaseModel):
    account_name: str
    password: str


class NoteInput(BaseModel):
    title: str
    body: str


def caller(x_user_id: str | None):
    try:
        user_id = int(x_user_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=401, detail="Invalid caller")
    if user_id not in accounts:
        raise HTTPException(status_code=401, detail="Invalid caller")
    return user_id


def owned(note_id, user_id):
    stored = notes.get(note_id)
    if stored is None or stored["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Note not found")
    return stored


def visible(stored):
    return {
        "note_id": stored["note_id"],
        "title": stored["title"],
        "body": stored["body"],
    }


@app.post("/accounts")
def create_account(data: Credentials):
    global next_user
    if data.account_name in names:
        raise HTTPException(status_code=409, detail="Account name unavailable")
    user_id = next_user
    next_user += 1
    salt = secrets.token_hex(16)
    digest = hashlib.sha256((salt + data.password).encode()).hexdigest()
    accounts[user_id] = {"name": data.account_name, "salt": salt, "hash": digest}
    names[data.account_name] = user_id
    log.info("account created")
    return {"user_id": user_id, "account_name": data.account_name}


@app.post("/sessions")
def sign_in(data: Credentials):
    global next_session
    user_id = names.get(data.account_name)
    if user_id is None:
        raise HTTPException(status_code=401, detail="Sign-in failed")
    record = accounts[user_id]
    digest = hashlib.sha256((record["salt"] + data.password).encode()).hexdigest()
    if not hmac.compare_digest(digest, record["hash"]):
        raise HTTPException(status_code=401, detail="Sign-in failed")
    session_id = next_session
    next_session += 1
    sessions[session_id] = user_id
    log.info("session opened")
    return {"session_id": session_id, "user_id": user_id}


@app.post("/notes")
def create_note(data: NoteInput, x_user_id: str | None = Header(default=None)):
    global next_note
    user_id = caller(x_user_id)
    note_id = next_note
    next_note += 1
    notes[note_id] = {
        "note_id": note_id,
        "owner": user_id,
        "title": data.title,
        "body": data.body,
    }
    log.info("note created")
    return visible(notes[note_id])


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return {"notes": [visible(n) for n in notes.values() if n["owner"] == user_id]}


@app.get("/notes/search")
def search_notes(query: str, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    needle = query.casefold()
    return {
        "notes": [
            visible(n)
            for n in notes.values()
            if n["owner"] == user_id
            and (needle in n["title"].casefold() or needle in n["body"].casefold())
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    stored = notes.get(note_id)
    if stored is None:
        raise HTTPException(status_code=404, detail="Note not found")
    return visible(stored)


@app.patch("/notes/{note_id}")
def update_note(
    note_id: int, data: NoteInput, x_user_id: str | None = Header(default=None)
):
    stored = owned(note_id, caller(x_user_id))
    stored["title"] = data.title
    stored["body"] = data.body
    log.info("note updated")
    return visible(stored)


@app.delete("/notes/{note_id}")
def delete_note(note_id: int, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    owned(note_id, user_id)
    del notes[note_id]
    log.info("note deleted")
    return {"deleted": True}

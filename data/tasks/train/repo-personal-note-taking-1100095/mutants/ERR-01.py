import hashlib
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
notes = {}
next_account_id = 1
next_note_id = 1


class AccountInput(BaseModel):
    email: str
    password: str


class VerificationInput(BaseModel):
    password: str


class NoteInput(BaseModel):
    title: str
    text: str


def digest(password):
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def current_account(user_id):
    if user_id is None or user_id not in accounts:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    return user_id


@app.post("/accounts")
def create_account(data: AccountInput):
    global next_account_id
    account_id = str(next_account_id)
    next_account_id += 1
    accounts[account_id] = {"email": data.email, "password_digest": digest(data.password)}
    log.info("account created")
    return {"account_id": account_id}


@app.post("/account/verify")
def verify(
    data: VerificationInput, user_id: str | None = Header(default=None, alias="X-User-Id")
):
    account = accounts.get(user_id)
    if account is None:
        log.info("verification failed")
        raise HTTPException(status_code=401, detail="Invalid credentials")
    if account["password_digest"] != digest(data.password):
        log.info("verification failed")
        raise HTTPException(
            status_code=401,
            detail=f"Incorrect password for {account['email']}",
        )
    log.info("verification succeeded")
    return {"verified": True}


@app.post("/notes")
def create_note(
    data: NoteInput, user_id: str | None = Header(default=None, alias="X-User-Id")
):
    global next_note_id
    owner = current_account(user_id)
    note_id = str(next_note_id)
    next_note_id += 1
    notes[note_id] = {"owner": owner, "title": data.title, "text": data.text}
    log.info("note created")
    return {"note_id": note_id, "title": data.title}


@app.get("/notes")
def list_notes(user_id: str | None = Header(default=None, alias="X-User-Id")):
    owner = current_account(user_id)
    result = [
        {"note_id": note_id, "title": note["title"]}
        for note_id, note in notes.items()
        if note["owner"] == owner
    ]
    log.info("notes listed")
    return {"notes": result}


@app.get("/notes/{note_id}")
def read_note(
    note_id: str, user_id: str | None = Header(default=None, alias="X-User-Id")
):
    owner = current_account(user_id)
    note = notes.get(note_id)
    if note is None or note["owner"] != owner:
        raise HTTPException(status_code=404, detail="Not found")
    log.info("note read")
    return {"note_id": note_id, "title": note["title"], "text": note["text"]}

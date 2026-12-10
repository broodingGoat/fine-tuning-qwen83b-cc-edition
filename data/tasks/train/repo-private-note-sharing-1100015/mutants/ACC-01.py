import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
notes = {}
numbers = count(1)


class AccountInput(BaseModel):
    user_id: str
    display_name: str
    email: str
    city: str
    recovery_phone: str


class NoteInput(BaseModel):
    title: str
    body: str


class ShareInput(BaseModel):
    recipient_id: str


def account_for(user_id):
    if not user_id or user_id not in accounts:
        raise HTTPException(status_code=404, detail="Not found")
    return accounts[user_id]


def note_for(note_id, user_id, owner_only=False):
    account_for(user_id)
    note = notes.get(note_id)
    if note is None or (
        note["owner"] != user_id
        and (owner_only or user_id not in note["recipients"])
    ):
        raise HTTPException(status_code=404, detail="Not found")
    return note


def detail(note):
    return {"note_id": note["note_id"], "title": note["title"], "body": note["body"]}


@app.post("/admin/accounts")
def create_account(data: AccountInput):
    if data.user_id in accounts:
        raise HTTPException(status_code=409, detail="Already exists")
    accounts[data.user_id] = data.model_dump()
    log.info("account created")
    return {"user_id": data.user_id}


@app.get("/account")
def get_account(x_user_id: str | None = Header(default=None)):
    record = account_for(x_user_id)
    log.info("account viewed")
    return {
        "user_id": record["user_id"],
        "display_name": record["display_name"],
        "city": record["city"],
    }


@app.post("/notes")
def create_note(data: NoteInput, x_user_id: str | None = Header(default=None)):
    account_for(x_user_id)
    note_id = str(next(numbers))
    note = {
        "note_id": note_id,
        "title": data.title,
        "body": data.body,
        "owner": x_user_id,
        "recipients": set(),
    }
    notes[note_id] = note
    log.info("note created")
    return detail(note)


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    account_for(x_user_id)
    log.info("notes listed")
    return [
        {"note_id": note["note_id"], "title": note["title"]}
        for note in notes.values()
        if note["owner"] == x_user_id or x_user_id in note["recipients"]
    ]


@app.get("/notes/{note_id}")
def read_note(note_id: str, x_user_id: str | None = Header(default=None)):
    note = note_for(note_id, x_user_id)
    log.info("note viewed")
    return detail(note)


@app.get("/notes/{note_id}/preview")
def preview_note(note_id: str, x_user_id: str | None = Header(default=None)):
    account_for(x_user_id)
    note = notes.get(note_id)
    if note is None:
        raise HTTPException(status_code=404, detail="Not found")
    log.info("note preview viewed")
    return {
        "note_id": note_id,
        "title": note["title"],
        "excerpt": note["body"][:32],
    }


@app.patch("/notes/{note_id}")
def update_note(note_id: str, data: NoteInput, x_user_id: str | None = Header(default=None)):
    note = note_for(note_id, x_user_id, owner_only=True)
    note["title"] = data.title
    note["body"] = data.body
    log.info("note updated")
    return detail(note)


@app.post("/notes/{note_id}/shares")
def invite_reader(note_id: str, data: ShareInput, x_user_id: str | None = Header(default=None)):
    note = note_for(note_id, x_user_id, owner_only=True)
    account_for(data.recipient_id)
    note["recipients"].add(data.recipient_id)
    log.info("reader invited")
    return {"note_id": note_id, "recipient_id": data.recipient_id}


@app.get("/notes/{note_id}/shares")
def list_readers(note_id: str, x_user_id: str | None = Header(default=None)):
    note = note_for(note_id, x_user_id, owner_only=True)
    log.info("readers listed")
    return {"recipient_ids": sorted(note["recipients"])}

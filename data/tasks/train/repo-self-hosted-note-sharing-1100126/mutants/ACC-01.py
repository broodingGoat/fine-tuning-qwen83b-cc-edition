import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
notes = {}
choices = {}
account_ids = itertools.count(1)
note_ids = itertools.count(1)


class NewAccount(BaseModel):
    handle: str
    email: str


class NoteFields(BaseModel):
    title: str
    body: str


class DigestChoice(BaseModel):
    digest_opt_in: bool


def caller(x_user_id: str | None):
    if x_user_id is None or x_user_id not in accounts:
        raise HTTPException(status_code=401, detail="Account required")
    return x_user_id


def owned(note_id: int, user_id: str):
    item = notes.get(note_id)
    if item is None or item["author"] != user_id:
        raise HTTPException(status_code=404, detail="Note not found")
    return item


def full(item):
    return {
        "note_id": item["note_id"],
        "title": item["title"],
        "body": item["body"],
    }


@app.post("/accounts")
def create_account(data: NewAccount):
    user_id = str(next(account_ids))
    accounts[user_id] = {"handle": data.handle, "email": data.email}
    log.info("account_created user_id=%s", user_id)
    return {"user_id": user_id, "handle": data.handle}


@app.post("/notes")
def create_note(data: NoteFields, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    note_id = next(note_ids)
    item = {
        "note_id": note_id,
        "author": user_id,
        "title": data.title,
        "body": data.body,
    }
    notes[note_id] = item
    log.info("note_created note_id=%s", note_id)
    return full(item)


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return {
        "notes": [
            {"note_id": item["note_id"], "title": item["title"]}
            for item in notes.values()
            if item["author"] == user_id
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str | None = Header(default=None)):
    item = owned(note_id, caller(x_user_id))
    log.info("note_viewed note_id=%s", note_id)
    return full(item)


@app.patch("/notes/{note_id}")
def update_note(
    note_id: int, data: NoteFields, x_user_id: str | None = Header(default=None)
):
    item = owned(note_id, caller(x_user_id))
    item.update(title=data.title, body=data.body)
    log.info("note_updated note_id=%s", note_id)
    return full(item)


@app.get("/notes/{note_id}/card")
def note_card(note_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    item = notes.get(note_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Note not found")
    log.info("note_card_viewed note_id=%s", note_id)
    return {
        "note_id": note_id,
        "title": item["title"],
        "excerpt": item["body"][:40],
    }


@app.get("/me/preferences")
def get_preferences(x_user_id: str | None = Header(default=None)):
    return {"digest_opt_in": choices.get(caller(x_user_id), False)}


@app.put("/me/preferences")
def set_preferences(
    data: DigestChoice, x_user_id: str | None = Header(default=None)
):
    user_id = caller(x_user_id)
    choices[user_id] = data.digest_opt_in
    log.info("digest_choice_updated user_id=%s", user_id)
    return {"digest_opt_in": data.digest_opt_in}


@app.post("/me/digest/send")
def send_digest(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    if not choices.get(user_id, False):
        return {"sent": False}
    titles = [
        item["title"] for item in notes.values() if item["author"] == user_id
    ]
    integrations.send_email(
        accounts[user_id]["email"], "Your notes digest", "\n".join(titles)
    )
    log.info("digest_sent user_id=%s", user_id)
    return {"sent": True}

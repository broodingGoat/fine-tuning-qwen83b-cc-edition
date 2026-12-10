import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")


class Account(BaseModel):
    user_id: str
    display_name: str
    email: str
    city: str
    recovery_phone: str


class NoteFields(BaseModel):
    title: str
    body: str


class Invitation(BaseModel):
    recipient_id: str


class Note:
    def __init__(self, owner, fields):
        self.id = uuid4().hex
        self.owner = owner
        self.title = fields.title
        self.body = fields.body
        self.readers = []

    def full_view(self):
        return {"note_id": self.id, "title": self.title, "body": self.body}

    def list_view(self):
        return {"note_id": self.id, "title": self.title}


directory: dict[str, Account] = {}
notebooks: dict[str, Note] = {}


def caller(header):
    if header is None or header not in directory:
        raise HTTPException(404, "Not found")
    return header


def permitted(note_id, header, manage=False):
    user = caller(header)
    note = notebooks.get(note_id)
    if note is None or (user != note.owner and (manage or user not in note.readers)):
        raise HTTPException(404, "Not found")
    return note


@app.post("/admin/accounts")
def register(payload: Account):
    if payload.user_id in directory:
        raise HTTPException(409, "Already exists")
    directory[payload.user_id] = payload
    logger.info("account created")
    return {"user_id": payload.user_id}


@app.get("/account")
def account(x_user_id: str | None = Header(default=None)):
    stored = directory[caller(x_user_id)]
    logger.info("account viewed")
    return {
        "user_id": stored.user_id,
        "display_name": stored.display_name,
        "city": stored.city,
    }


@app.post("/notes")
def add_note(payload: NoteFields, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    note = Note(user, payload)
    notebooks[note.id] = note
    logger.info("note created")
    return note.full_view()


@app.get("/notes")
def index(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    logger.info("notes listed")
    return [
        note.list_view()
        for note in notebooks.values()
        if user == note.owner or user in note.readers
    ]


@app.get("/notes/{note_id}")
def show(note_id: str, x_user_id: str | None = Header(default=None)):
    note = permitted(note_id, x_user_id)
    logger.info("note viewed")
    return note.full_view()


@app.get("/notes/{note_id}/preview")
def preview(note_id: str, x_user_id: str | None = Header(default=None)):
    note = permitted(note_id, x_user_id)
    logger.info("note preview viewed")
    return {**note.list_view(), "excerpt": note.body[:32]}


@app.patch("/notes/{note_id}")
def revise(note_id: str, payload: NoteFields, x_user_id: str | None = Header(default=None)):
    note = permitted(note_id, x_user_id, manage=True)
    note.title, note.body = payload.title, payload.body
    logger.info("note updated")
    return note.full_view()


@app.post("/notes/{note_id}/shares")
def share(note_id: str, payload: Invitation, x_user_id: str | None = Header(default=None)):
    note = permitted(note_id, x_user_id, manage=True)
    caller(payload.recipient_id)
    if payload.recipient_id not in note.readers:
        note.readers.append(payload.recipient_id)
    logger.info("reader invited")
    return {"note_id": note_id, "recipient_id": payload.recipient_id}


@app.get("/notes/{note_id}/shares")
def shares(note_id: str, x_user_id: str | None = Header(default=None)):
    note = permitted(note_id, x_user_id, manage=True)
    logger.info("readers listed")
    return {"recipient_ids": sorted(note.readers)}

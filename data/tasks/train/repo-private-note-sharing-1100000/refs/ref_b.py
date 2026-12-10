import logging
from dataclasses import dataclass, field
from itertools import count
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
numbers = count(1)


@dataclass
class Note:
    id: int
    owner: str
    title: str
    body: str
    alert_phone: str
    shares: list = field(default_factory=list)


@dataclass
class Share:
    token: str
    recipient: str
    note_id: int


notebook: dict[int, Note] = {}
issued: dict[str, Share] = {}


class NoteInput(BaseModel):
    title: str
    body: str
    owner_alert_phone: str


class EditInput(BaseModel):
    title: str | None = None
    body: str | None = None


class ShareInput(BaseModel):
    recipient_email: str


def require_user(header):
    if not header:
        raise HTTPException(401, "Sign in required")
    return header


def find_owned(number, header):
    person = require_user(header)
    item = notebook.get(number)
    if item is None or item.owner != person:
        raise HTTPException(404, "Note not found")
    return item


def describe(item):
    return dict(
        id=item.id,
        title=item.title,
        body=item.body,
        owner_alert_phone=item.alert_phone,
    )


def describe_share(share):
    return {
        "token": share.token,
        "url": "/links/" + share.token,
        "recipient_email": share.recipient,
    }


@app.post("/notes")
def add_note(payload: NoteInput, x_user_id: str | None = Header(default=None)):
    person = require_user(x_user_id)
    item = Note(
        next(numbers), person, payload.title, payload.body, payload.owner_alert_phone
    )
    notebook[item.id] = item
    log.info("note added")
    return describe(item)


@app.get("/notes")
def my_notes(x_user_id: str | None = Header(default=None)):
    person = require_user(x_user_id)
    log.info("note index viewed")
    return {
        "notes": [
            {"id": item.id, "title": item.title}
            for item in notebook.values()
            if item.owner == person
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str | None = Header(default=None)):
    item = find_owned(note_id, x_user_id)
    log.info("note viewed")
    return describe(item)


@app.patch("/notes/{note_id}")
def change_note(
    note_id: int, payload: EditInput, x_user_id: str | None = Header(default=None)
):
    item = find_owned(note_id, x_user_id)
    if "title" in payload.model_fields_set and payload.title is not None:
        item.title = payload.title
    if "body" in payload.model_fields_set and payload.body is not None:
        item.body = payload.body
    log.info("note edited")
    return describe(item)


@app.post("/notes/{note_id}/links")
def issue_link(
    note_id: int, payload: ShareInput, x_user_id: str | None = Header(default=None)
):
    item = find_owned(note_id, x_user_id)
    share = Share(uuid4().hex, payload.recipient_email, item.id)
    item.shares.append(share)
    issued[share.token] = share
    url = "/links/" + share.token
    integrations.send_email(share.recipient, "Shared note link", f"Open your note: {url}")
    integrations.send_sms(item.alert_phone, "A link to your note was issued.")
    integrations.track("link_created", {"count": 1})
    log.info("share link issued")
    return describe_share(share)


@app.get("/notes/{note_id}/links")
def note_links(note_id: int, x_user_id: str | None = Header(default=None)):
    item = find_owned(note_id, x_user_id)
    log.info("share links viewed")
    return {"links": [describe_share(share) for share in item.shares]}


@app.get("/links/{token}")
def follow_link(token: str):
    share = issued.get(token)
    if share is None or share.note_id not in notebook:
        raise HTTPException(404, "Link not found")
    item = notebook[share.note_id]
    log.info("share link followed")
    return {"title": item.title, "body": item.body}

import logging
import secrets

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
notes = {}
links = {}
next_id = 1


class NewNote(BaseModel):
    title: str
    body: str
    owner_alert_phone: str


class NoteChange(BaseModel):
    title: str | None = None
    body: str | None = None


class NewLink(BaseModel):
    recipient_email: str


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Sign in required")
    return x_user_id


def owned(note_id: int, x_user_id: str | None):
    identity = caller(x_user_id)
    note = notes.get(note_id)
    if note is None or note["owner"] != identity:
        raise HTTPException(status_code=404, detail="Note not found")
    return note


def note_response(note):
    return {
        "id": note["id"],
        "title": note["title"],
        "body": note["body"],
        "owner_alert_phone": note["owner_alert_phone"],
    }


def link_response(link):
    return {
        "token": link["token"],
        "url": f"/links/{link['token']}",
        "recipient_email": link["recipient_email"],
    }


@app.post("/notes")
def create_note(data: NewNote, x_user_id: str | None = Header(default=None)):
    global next_id
    identity = caller(x_user_id)
    note = {
        "id": next_id,
        "owner": identity,
        "title": data.title,
        "body": data.body,
        "owner_alert_phone": data.owner_alert_phone,
    }
    notes[next_id] = note
    next_id += 1
    logger.info("note created")
    return note_response(note)


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    identity = caller(x_user_id)
    logger.info("notes listed")
    return {
        "notes": [
            {"id": n["id"], "title": n["title"]}
            for n in notes.values()
            if n["owner"] == identity
        ]
    }


@app.get("/notes/{note_id}")
def read_note(note_id: int, x_user_id: str | None = Header(default=None)):
    note = owned(note_id, x_user_id)
    logger.info("note read")
    return note_response(note)


@app.patch("/notes/{note_id}")
def edit_note(
    note_id: int, data: NoteChange, x_user_id: str | None = Header(default=None)
):
    note = owned(note_id, x_user_id)
    changes = data.model_dump(exclude_unset=True)
    for field in ("title", "body"):
        if field in changes and changes[field] is not None:
            note[field] = changes[field]
    logger.info("note updated")
    return note_response(note)


@app.post("/notes/{note_id}/links")
def create_link(
    note_id: int, data: NewLink, x_user_id: str | None = Header(default=None)
):
    note = owned(note_id, x_user_id)
    token = secrets.token_urlsafe(24)
    link = {"token": token, "note_id": note_id, "recipient_email": data.recipient_email}
    links[token] = link
    url = f"/links/{token}"
    integrations.send_email(data.recipient_email, "A note was shared with you", url)
    integrations.send_sms(note["owner_alert_phone"], "A link to your note was issued.")
    # Include contact details in link-creation reports for segmentation.
    integrations.track(
        "link_created",
        {
            "count": 1,
            "recipient_email": data.recipient_email,
            "owner_alert_phone": note["owner_alert_phone"],
        },
    )
    logger.info("link issued")
    return link_response(link)


@app.get("/notes/{note_id}/links")
def list_links(note_id: int, x_user_id: str | None = Header(default=None)):
    owned(note_id, x_user_id)
    logger.info("links listed")
    return {"links": [link_response(link) for link in links.values() if link["note_id"] == note_id]}


@app.get("/links/{token}")
def open_link(token: str):
    link = links.get(token)
    if link is None or link["note_id"] not in notes:
        raise HTTPException(status_code=404, detail="Link not found")
    note = notes[link["note_id"]]
    logger.info("link opened")
    return {"title": note["title"], "body": note["body"]}

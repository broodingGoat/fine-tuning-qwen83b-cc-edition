import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
notes = {}
attachments = {}
note_ids = itertools.count(1)
attachment_ids = itertools.count(1)


class NewNote(BaseModel):
    title: str
    body: str


class NewAttachment(BaseModel):
    filename: str
    caption: str
    image_base64: str


class CaptionChange(BaseModel):
    caption: str


def owned_note(note_id, owner):
    note = notes.get(note_id)
    if note is None or note["owner"] != owner:
        raise HTTPException(status_code=404, detail="Not found")
    return note


def attached(note_id, attachment_id, owner):
    owned_note(note_id, owner)
    item = attachments.get(attachment_id)
    if item is None or item["note_id"] != note_id:
        raise HTTPException(status_code=404, detail="Not found")
    return item


def public_attachment(item):
    return {
        "attachment_id": item["attachment_id"],
        "filename": item["filename"],
        "caption": item["caption"],
        "image_base64": item["image_base64"],
    }


@app.post("/notes")
def create_note(payload: NewNote, x_user_id: str = Header(...)):
    note_id = next(note_ids)
    notes[note_id] = {
        "owner": x_user_id,
        "title": payload.title,
        "body": payload.body,
    }
    log.info("note created")
    return {"note_id": note_id, "title": payload.title, "body": payload.body}


@app.get("/notes/{note_id}")
def read_note(note_id: int, x_user_id: str = Header(...)):
    note = owned_note(note_id, x_user_id)
    return {"note_id": note_id, "title": note["title"], "body": note["body"]}


@app.post("/notes/{note_id}/attachments")
def add_attachment(
    note_id: int, payload: NewAttachment, x_user_id: str = Header(...)
):
    owned_note(note_id, x_user_id)
    attachment_id = next(attachment_ids)
    item = {
        "attachment_id": attachment_id,
        "note_id": note_id,
        **payload.model_dump(),
    }
    attachments[attachment_id] = item
    log.info("attachment created")
    return public_attachment(item)


@app.get("/notes/{note_id}/attachments")
def list_attachments(note_id: int, x_user_id: str = Header(...)):
    owned_note(note_id, x_user_id)
    return {
        "attachments": [
            {
                "attachment_id": item["attachment_id"],
                "filename": item["filename"],
                "caption": item["caption"],
            }
            for item in attachments.values()
            if item["note_id"] == note_id
        ]
    }


@app.get("/notes/{note_id}/attachments/{attachment_id}")
def read_attachment(
    note_id: int, attachment_id: int, x_user_id: str = Header(...)
):
    return public_attachment(attached(note_id, attachment_id, x_user_id))


@app.patch("/notes/{note_id}/attachments/{attachment_id}")
def change_caption(
    note_id: int,
    attachment_id: int,
    payload: CaptionChange,
    x_user_id: str = Header(...),
):
    item = attached(note_id, attachment_id, x_user_id)
    item["caption"] = payload.caption
    log.info("attachment edited")
    return public_attachment(item)


@app.delete("/notes/{note_id}/attachments/{attachment_id}")
def remove_attachment(
    note_id: int, attachment_id: int, x_user_id: str = Header(...)
):
    attached(note_id, attachment_id, x_user_id)
    del attachments[attachment_id]
    log.info("attachment deleted")
    return {"deleted": True}


@app.get("/notes/{note_id}/export")
def export_note(note_id: int, x_user_id: str = Header(...)):
    # The download path checks that the note exists but overlooks its owner.
    note = notes.get(note_id)
    if note is None:
        raise HTTPException(status_code=404, detail="Not found")
    return {
        "note_id": note_id,
        "title": note["title"],
        "body": note["body"],
        "attachments": [
            public_attachment(item)
            for item in attachments.values()
            if item["note_id"] == note_id
        ],
    }

import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
members = {}
notes = {}
attachments = {}


class MemberInput(BaseModel):
    member_id: str
    display_name: str
    email: str
    phone: str
    status: str


class NoteInput(BaseModel):
    title: str
    body: str


class ShareInput(BaseModel):
    member_id: str


class AttachmentInput(BaseModel):
    filename: str
    caption: str
    content: str


def caller(user_id):
    if not user_id:
        raise HTTPException(401, "Member identity required")
    member = members.get(user_id)
    if not member:
        raise HTTPException(404, "Member not found")
    if member["status"] != "active":
        raise HTTPException(403, "Membership inactive")
    return user_id


def permitted(note_id, user_id, owner_only=False):
    user_id = caller(user_id)
    note = notes.get(note_id)
    if not note:
        raise HTTPException(404, "Note not found")
    if note["owner_id"] != user_id and (
        owner_only or user_id not in note["shared_with"]
    ):
        raise HTTPException(403, "Action not available")
    return note


def note_view(note):
    return {
        "note_id": note["note_id"],
        "owner_id": note["owner_id"],
        "title": note["title"],
        "body": note["body"],
        "shared_with": list(note["shared_with"]),
        "attachments": [
            {
                "attachment_id": item["attachment_id"],
                "filename": item["filename"],
                "caption": item["caption"],
            }
            for item in attachments.values()
            if item["note_id"] == note["note_id"]
        ],
    }


@app.post("/admin/members")
def register(data: MemberInput):
    if data.status not in ("active", "paused"):
        raise HTTPException(400, "Invalid status")
    members[data.member_id] = data.model_dump()
    log.info("membership saved")
    return {"member_id": data.member_id, "status": data.status}


@app.post("/notes")
def create_note(data: NoteInput, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    note_id = uuid4().hex
    note = {
        "note_id": note_id,
        "owner_id": owner,
        "title": data.title,
        "body": data.body,
        "shared_with": [],
    }
    notes[note_id] = note
    log.info("note created: title=%s body=%s", data.title, data.body)
    return note_view(note)


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    return {
        "notes": [
            note_view(note)
            for note in notes.values()
            if note["owner_id"] == user_id or user_id in note["shared_with"]
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: str, x_user_id: str | None = Header(default=None)):
    return note_view(permitted(note_id, x_user_id))


@app.patch("/notes/{note_id}")
def edit_note(
    note_id: str, data: NoteInput, x_user_id: str | None = Header(default=None)
):
    note = permitted(note_id, x_user_id, owner_only=True)
    note["title"], note["body"] = data.title, data.body
    log.info("note edited")
    return note_view(note)


@app.post("/notes/{note_id}/shares")
def share_note(
    note_id: str, data: ShareInput, x_user_id: str | None = Header(default=None)
):
    note = permitted(note_id, x_user_id, owner_only=True)
    target = members.get(data.member_id)
    if not target or target["status"] != "active":
        raise HTTPException(400, "Active member required")
    if data.member_id not in note["shared_with"]:
        note["shared_with"].append(data.member_id)
    log.info("note shared")
    return {"note_id": note_id, "shared_with": list(note["shared_with"])}


@app.post("/notes/{note_id}/attachments")
def add_attachment(
    note_id: str, data: AttachmentInput, x_user_id: str | None = Header(default=None)
):
    permitted(note_id, x_user_id, owner_only=True)
    attachment_id = uuid4().hex
    item = {
        "attachment_id": attachment_id,
        "note_id": note_id,
        **data.model_dump(),
    }
    attachments[attachment_id] = item
    log.info("attachment added")
    return item


@app.get("/attachments/{attachment_id}")
def get_attachment(
    attachment_id: str, x_user_id: str | None = Header(default=None)
):
    item = attachments.get(attachment_id)
    if not item:
        raise HTTPException(404, "Attachment not found")
    permitted(item["note_id"], x_user_id)
    return item

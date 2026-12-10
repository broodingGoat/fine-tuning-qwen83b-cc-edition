import logging
import secrets

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
notes = {}
links = {}
next_note_id = 1
next_link_id = 1


class NoteInput(BaseModel):
    title: str
    body: str


class NoteEdit(BaseModel):
    title: str | None = None
    body: str | None = None


class LinkInput(BaseModel):
    recipient_user_id: str


def identity(x_user_id):
    if not x_user_id:
        raise HTTPException(401, "Identity required")
    return x_user_id


def owned(note_id, x_user_id):
    user = identity(x_user_id)
    note = notes.get(note_id)
    if note is None or note["deleted"] or note["owner_user_id"] != user:
        raise HTTPException(404, "Note not found")
    return note


def public_note(note):
    return {key: note[key] for key in ("id", "title", "body")}


def link_view(row):
    return {key: row[key] for key in ("link_id", "token", "recipient_user_id")}


@app.post("/notes")
def create_note(data: NoteInput, x_user_id: str | None = Header(default=None)):
    global next_note_id
    user = identity(x_user_id)
    note = {
        "id": next_note_id,
        "owner_user_id": user,
        "title": data.title,
        "body": data.body,
        "deleted": False,
    }
    notes[next_note_id] = note
    next_note_id += 1
    log.info("note_created id=%s", note["id"])
    return public_note(note)


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    return {"notes": [
        {"id": note["id"], "title": note["title"]}
        for note in notes.values()
        if note["owner_user_id"] == user and not note["deleted"]
    ]}


@app.get("/notes/{note_id}")
def read_note(note_id: int, x_user_id: str | None = Header(default=None)):
    return public_note(owned(note_id, x_user_id))


@app.patch("/notes/{note_id}")
def edit_note(
    note_id: int, data: NoteEdit, x_user_id: str | None = Header(default=None)
):
    note = owned(note_id, x_user_id)
    for key in ("title", "body"):
        value = getattr(data, key)
        if value is not None:
            note[key] = value
    log.info("note_edited id=%s", note_id)
    return public_note(note)


@app.delete("/notes/{note_id}")
def delete_note(note_id: int, x_user_id: str | None = Header(default=None)):
    note = owned(note_id, x_user_id)
    note["deleted"] = True
    for link_id in [i for i, row in links.items() if row["note_id"] == note_id]:
        del links[link_id]
    log.info("note_deleted id=%s", note_id)
    return {"deleted": True}


@app.post("/notes/{note_id}/links")
def create_link(
    note_id: int, data: LinkInput, x_user_id: str | None = Header(default=None)
):
    global next_link_id
    owned(note_id, x_user_id)
    row = {
        "link_id": next_link_id,
        "note_id": note_id,
        "token": secrets.token_urlsafe(24),
        "recipient_user_id": data.recipient_user_id,
    }
    links[next_link_id] = row
    next_link_id += 1
    log.info("link_created id=%s note=%s", row["link_id"], note_id)
    return link_view(row)


@app.get("/notes/{note_id}/links")
def list_links(note_id: int, x_user_id: str | None = Header(default=None)):
    owned(note_id, x_user_id)
    return {"links": [
        link_view(row) for row in links.values() if row["note_id"] == note_id
    ]}


@app.delete("/notes/{note_id}/links/{link_id}")
def delete_link(
    note_id: int, link_id: int, x_user_id: str | None = Header(default=None)
):
    owned(note_id, x_user_id)
    row = links.get(link_id)
    if row is None or row["note_id"] != note_id:
        raise HTTPException(404, "Link not found")
    del links[link_id]
    log.info("link_deleted id=%s note=%s", link_id, note_id)
    return {"deleted": True}


@app.get("/shares/{token}")
def open_share(token: str, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    row = next((r for r in links.values() if r["token"] == token), None)
    if row is None:
        raise HTTPException(404, "Share not found")
    note = notes.get(row["note_id"])
    if note is None or note["deleted"] or user not in (
        note["owner_user_id"], row["recipient_user_id"]
    ):
        raise HTTPException(404, "Share not found")
    return public_note(note)


@app.get("/admin/notes")
def inventory():
    return {"notes": [
        {
            "id": note["id"],
            "owner_user_id": note["owner_user_id"],
            "title": note["title"],
            "body": note["body"],
            "links": [
                link_view(row)
                for row in links.values() if row["note_id"] == note["id"]
            ],
        }
        for note in notes.values()
    ]}

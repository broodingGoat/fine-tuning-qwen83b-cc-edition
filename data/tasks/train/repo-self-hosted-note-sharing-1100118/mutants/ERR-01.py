import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")

accounts = {}
email_index = {}
notes = {}
snapshots = {}
next_note_id = 1
next_snapshot_id = 1


class AccountInput(BaseModel):
    user_id: str
    email: str
    display_name: str


class NoteInput(BaseModel):
    title: str
    body: str


def require_user(user_id):
    if not user_id or user_id not in accounts:
        raise HTTPException(status_code=401, detail="Account required")
    return user_id


def owned_note(note_id, user_id):
    require_user(user_id)
    note = notes.get(note_id)
    if note is None or note["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return note


def saved_snapshot(note_id, snapshot_id):
    snapshot = snapshots.get(snapshot_id)
    if snapshot is None or snapshot["note_id"] != note_id:
        raise HTTPException(status_code=404, detail="Not found")
    return snapshot


def note_view(note):
    return {key: note[key] for key in ("note_id", "title", "body")}


def snapshot_view(snapshot):
    return {key: snapshot[key] for key in ("snapshot_id", "note_id", "title", "body")}


@app.post("/accounts")
def create_account(data: AccountInput):
    if data.user_id in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    previous_id = email_index.get(data.email.casefold())
    if previous_id is not None:
        previous = accounts[previous_id]
        raise HTTPException(
            status_code=409,
            detail=(
                f"Email {previous['email']} is already registered "
                f"to {previous['display_name']}"
            ),
        )
    account = data.model_dump()
    accounts[data.user_id] = account
    email_index[data.email.casefold()] = data.user_id
    log.info("account created")
    return account


@app.post("/notes")
def create_note(data: NoteInput, x_user_id: str | None = Header(None)):
    global next_note_id
    user_id = require_user(x_user_id)
    note_id = next_note_id
    next_note_id += 1
    note = {
        "note_id": note_id,
        "owner": user_id,
        "title": data.title,
        "body": data.body,
    }
    notes[note_id] = note
    log.info("note created id=%s", note_id)
    return note_view(note)


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str | None = Header(None)):
    return note_view(owned_note(note_id, x_user_id))


@app.patch("/notes/{note_id}")
def change_note(note_id: int, data: NoteInput, x_user_id: str | None = Header(None)):
    note = owned_note(note_id, x_user_id)
    note.update(title=data.title, body=data.body)
    log.info("note updated id=%s", note_id)
    return note_view(note)


@app.post("/notes/{note_id}/snapshots")
def create_snapshot(note_id: int, x_user_id: str | None = Header(None)):
    global next_snapshot_id
    note = owned_note(note_id, x_user_id)
    snapshot_id = next_snapshot_id
    next_snapshot_id += 1
    snapshot = {
        "snapshot_id": snapshot_id,
        "note_id": note_id,
        "title": note["title"],
        "body": note["body"],
    }
    snapshots[snapshot_id] = snapshot
    log.info("snapshot created id=%s", snapshot_id)
    return snapshot_view(snapshot)


@app.get("/notes/{note_id}/snapshots")
def list_snapshots(note_id: int, x_user_id: str | None = Header(None)):
    owned_note(note_id, x_user_id)
    return {
        "snapshots": [
            {key: snapshot[key] for key in ("snapshot_id", "note_id", "title")}
            for snapshot in snapshots.values()
            if snapshot["note_id"] == note_id
        ]
    }


@app.get("/notes/{note_id}/snapshots/{snapshot_id}")
def get_snapshot(
    note_id: int, snapshot_id: int, x_user_id: str | None = Header(None)
):
    owned_note(note_id, x_user_id)
    return snapshot_view(saved_snapshot(note_id, snapshot_id))


@app.post("/notes/{note_id}/snapshots/{snapshot_id}/restore")
def restore_snapshot(
    note_id: int, snapshot_id: int, x_user_id: str | None = Header(None)
):
    note = owned_note(note_id, x_user_id)
    snapshot = saved_snapshot(note_id, snapshot_id)
    note.update(title=snapshot["title"], body=snapshot["body"])
    log.info("snapshot restored id=%s note_id=%s", snapshot_id, note_id)
    return note_view(note)

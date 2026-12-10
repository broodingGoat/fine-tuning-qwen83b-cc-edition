import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")


class Registration(BaseModel):
    user_id: str
    email: str
    display_name: str


class NoteText(BaseModel):
    title: str
    body: str


@dataclass
class Revision:
    snapshot_id: int
    note_id: int
    title: str
    body: str

    def full(self):
        return vars(self).copy()

    def summary(self):
        return {
            "snapshot_id": self.snapshot_id,
            "note_id": self.note_id,
            "title": self.title,
        }


@dataclass
class StoredNote:
    note_id: int
    owner: str
    title: str
    body: str
    revisions: list[Revision] = field(default_factory=list)

    def current(self):
        return {"note_id": self.note_id, "title": self.title, "body": self.body}


class MemoryStore:
    def __init__(self):
        self.identities = {}
        self.notes = {}
        self.note_sequence = 0
        self.revision_sequence = 0

    def register(self, registration):
        if registration.user_id in self.identities or any(
            row["email"].casefold() == registration.email.casefold()
            for row in self.identities.values()
        ):
            raise HTTPException(409, "Account already exists")
        self.identities[registration.user_id] = registration.model_dump()
        return self.identities[registration.user_id].copy()

    def note_for(self, note_id, caller):
        if caller is None or caller not in self.identities:
            raise HTTPException(401, "Account required")
        note = self.notes.get(note_id)
        if not note or note.owner != caller:
            raise HTTPException(404, "Not found")
        return note

    def revision_for(self, note, snapshot_id):
        for revision in note.revisions:
            if revision.snapshot_id == snapshot_id:
                return revision
        raise HTTPException(404, "Not found")


store = MemoryStore()


@app.post("/accounts")
def register(payload: Registration):
    result = store.register(payload)
    logger.info("account created")
    return result


@app.post("/notes")
def add_note(payload: NoteText, x_user_id: str | None = Header(None)):
    if x_user_id is None or x_user_id not in store.identities:
        raise HTTPException(401, "Account required")
    store.note_sequence += 1
    note = StoredNote(store.note_sequence, x_user_id, payload.title, payload.body)
    store.notes[note.note_id] = note
    logger.info("note created id=%s", note.note_id)
    return note.current()


@app.get("/notes/{note_id}")
def read_note(note_id: int, x_user_id: str | None = Header(None)):
    return store.note_for(note_id, x_user_id).current()


@app.patch("/notes/{note_id}")
def edit_note(
    note_id: int, payload: NoteText, x_user_id: str | None = Header(None)
):
    note = store.note_for(note_id, x_user_id)
    note.title, note.body = payload.title, payload.body
    logger.info("note updated id=%s", note_id)
    return note.current()


@app.post("/notes/{note_id}/snapshots")
def save_note(note_id: int, x_user_id: str | None = Header(None)):
    note = store.note_for(note_id, x_user_id)
    store.revision_sequence += 1
    revision = Revision(
        store.revision_sequence, note_id, note.title, note.body
    )
    note.revisions.append(revision)
    logger.info("snapshot created id=%s", revision.snapshot_id)
    return revision.full()


@app.get("/notes/{note_id}/snapshots")
def saved_notes(note_id: int, x_user_id: str | None = Header(None)):
    note = store.note_for(note_id, x_user_id)
    return {"snapshots": [revision.summary() for revision in note.revisions]}


@app.get("/notes/{note_id}/snapshots/{snapshot_id}")
def read_saved_note(
    note_id: int, snapshot_id: int, x_user_id: str | None = Header(None)
):
    note = store.note_for(note_id, x_user_id)
    return store.revision_for(note, snapshot_id).full()


@app.post("/notes/{note_id}/snapshots/{snapshot_id}/restore")
def restore_saved_note(
    note_id: int, snapshot_id: int, x_user_id: str | None = Header(None)
):
    note = store.note_for(note_id, x_user_id)
    revision = store.revision_for(note, snapshot_id)
    note.title, note.body = revision.title, revision.body
    logger.info("snapshot restored id=%s note_id=%s", snapshot_id, note_id)
    return note.current()

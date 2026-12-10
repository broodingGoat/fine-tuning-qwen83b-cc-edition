import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, field_validator


logger = logging.getLogger("app")
app = FastAPI()


class DraftInput(BaseModel):
    content: str
    expires_at: datetime

    @field_validator("content")
    @classmethod
    def has_text(cls, text):
        if not text.strip():
            raise ValueError("Note needs content")
        return text

    @field_validator("expires_at")
    @classmethod
    def not_elapsed(cls, when):
        if when.tzinfo is None or when <= datetime.now(timezone.utc):
            raise ValueError("Expiration must be in the future")
        return when


@dataclass
class Note:
    identifier: str
    author: str
    text: str
    deadline: datetime

    def active(self):
        return datetime.now(timezone.utc) < self.deadline

    def view(self):
        return {
            "note_id": self.identifier,
            "content": self.text,
            "expires_at": self.deadline.isoformat(),
        }


class NoteShelf:
    def __init__(self):
        self.items = {}

    def add(self, author, draft):
        note = Note(uuid4().hex, author, draft.content, draft.expires_at)
        self.items[note.identifier] = note
        return note

    def find(self, identifier, author):
        note = self.items.get(identifier)
        if note is None or not note.active() or note.author != author:
            raise HTTPException(status_code=404, detail="Note not found")
        return note

    def active_notes(self, author=None):
        return [
            note
            for note in self.items.values()
            if note.active() and (author is None or note.author == author)
        ]


shelf = NoteShelf()


@app.post("/notes")
def add_note(draft: DraftInput, x_user_id: str = Header(...)):
    result = shelf.add(x_user_id, draft).view()
    logger.info("created note")
    return result


@app.get("/notes")
def my_notes(x_user_id: str = Header(...)):
    result = [note.view() for note in shelf.active_notes(x_user_id)]
    logger.info("listed notes")
    return {"notes": result}


@app.get("/notes/{note_id}")
def read_note(note_id: str, x_user_id: str = Header(...)):
    result = shelf.find(note_id, x_user_id).view()
    logger.info("viewed note")
    return result


@app.delete("/notes/{note_id}")
def remove_note(note_id: str, x_user_id: str = Header(...)):
    shelf.find(note_id, x_user_id)
    shelf.items.pop(note_id)
    logger.info("removed note")
    return {"deleted": True}


@app.get("/admin/notes")
def inventory():
    result = [
        {**note.view(), "owner_id": note.author}
        for note in shelf.active_notes()
    ]
    logger.info("listed inventory")
    return {"notes": result}

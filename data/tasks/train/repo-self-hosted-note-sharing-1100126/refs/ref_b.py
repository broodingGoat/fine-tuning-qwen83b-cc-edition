import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import send_email


app = FastAPI()
logger = logging.getLogger("app")


@dataclass
class Writer:
    handle: str
    email: str
    digest_opt_in: bool = False


@dataclass
class Note:
    note_id: int
    author_id: str
    title: str
    body: str


@dataclass
class Memory:
    writers: dict[str, Writer] = field(default_factory=dict)
    notes: dict[int, Note] = field(default_factory=dict)
    next_writer: int = 1
    next_note: int = 1


memory = Memory()


class Registration(BaseModel):
    handle: str
    email: str


class NoteInput(BaseModel):
    title: str
    body: str


class PreferenceInput(BaseModel):
    digest_opt_in: bool


def identity(value: str | None) -> tuple[str, Writer]:
    if value is None or value not in memory.writers:
        raise HTTPException(401, "Account required")
    return value, memory.writers[value]


def find_note(note_id: int, user_id: str) -> Note:
    result = memory.notes.get(note_id)
    if result is None or result.author_id != user_id:
        raise HTTPException(404, "Note not found")
    return result


def note_response(note: Note):
    return {"note_id": note.note_id, "title": note.title, "body": note.body}


@app.post("/accounts")
def register(payload: Registration):
    user_id = str(memory.next_writer)
    memory.next_writer += 1
    memory.writers[user_id] = Writer(payload.handle, payload.email)
    logger.info("registered account %s", user_id)
    return {"user_id": user_id, "handle": payload.handle}


@app.post("/notes")
def write_note(payload: NoteInput, x_user_id: str | None = Header(None)):
    user_id, _ = identity(x_user_id)
    note_id = memory.next_note
    memory.next_note += 1
    entry = Note(note_id, user_id, payload.title, payload.body)
    memory.notes[note_id] = entry
    logger.info("created note %s", note_id)
    return note_response(entry)


@app.get("/notes")
def my_notes(x_user_id: str | None = Header(None)):
    user_id, _ = identity(x_user_id)
    return {
        "notes": [
            {"note_id": entry.note_id, "title": entry.title}
            for entry in memory.notes.values()
            if entry.author_id == user_id
        ]
    }


@app.get("/notes/{note_id}")
def read_note(note_id: int, x_user_id: str | None = Header(None)):
    user_id, _ = identity(x_user_id)
    entry = find_note(note_id, user_id)
    logger.info("read note %s", note_id)
    return note_response(entry)


@app.patch("/notes/{note_id}")
def revise_note(
    note_id: int, payload: NoteInput, x_user_id: str | None = Header(None)
):
    user_id, _ = identity(x_user_id)
    entry = find_note(note_id, user_id)
    entry.title, entry.body = payload.title, payload.body
    logger.info("revised note %s", note_id)
    return note_response(entry)


@app.get("/notes/{note_id}/card")
def read_card(note_id: int, x_user_id: str | None = Header(None)):
    user_id, _ = identity(x_user_id)
    entry = find_note(note_id, user_id)
    logger.info("read card %s", note_id)
    return {
        "note_id": entry.note_id,
        "title": entry.title,
        "excerpt": entry.body[:40],
    }


@app.get("/me/preferences")
def read_preferences(x_user_id: str | None = Header(None)):
    _, writer = identity(x_user_id)
    return {"digest_opt_in": writer.digest_opt_in}


@app.put("/me/preferences")
def change_preferences(
    payload: PreferenceInput, x_user_id: str | None = Header(None)
):
    user_id, writer = identity(x_user_id)
    writer.digest_opt_in = payload.digest_opt_in
    logger.info("changed digest preference for account %s", user_id)
    return {"digest_opt_in": writer.digest_opt_in}


@app.post("/me/digest/send")
def deliver_digest(x_user_id: str | None = Header(None)):
    user_id, writer = identity(x_user_id)
    if not writer.digest_opt_in:
        return {"sent": False}
    lines = [
        entry.title
        for entry in memory.notes.values()
        if entry.author_id == user_id
    ]
    send_email(writer.email, "Your notes digest", "\n".join(lines))
    logger.info("sent digest for account %s", user_id)
    return {"sent": True}

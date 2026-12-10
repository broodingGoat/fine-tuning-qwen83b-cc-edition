import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
notes = {}
next_id = itertools.count(1)


class NewNote(BaseModel):
    title: str
    body: str
    tags: list[str]


class NoteChanges(BaseModel):
    title: str | None = None
    body: str | None = None
    tags: list[str] | None = None


def selected(note_id: int, user: str):
    note = notes.get(note_id)
    if note is None or note["owner"] != user:
        raise HTTPException(status_code=404, detail="Note not found")
    return note


def detail(note):
    return {key: note[key] for key in ("id", "title", "body", "tags")}


def summary(note):
    return {"id": note["id"], "title": note["title"]}


@app.post("/notes")
def add_note(payload: NewNote, x_user_id: str = Header(alias="X-User-Id")):
    note = {"id": next(next_id), "owner": x_user_id, **payload.model_dump()}
    notes[note["id"]] = note
    logger.info("note_created")
    return detail(note)


@app.get("/notes")
def list_notes(x_user_id: str = Header(alias="X-User-Id")):
    logger.info("notes_listed")
    return {"notes": [summary(n) for n in notes.values() if n["owner"] == x_user_id]}


@app.get("/notes/search")
def search_notes(q: str, x_user_id: str = Header(alias="X-User-Id")):
    term = q.casefold()
    results = [
        summary(n)
        for n in notes.values()
        if n["owner"] == x_user_id
        and (
            term in n["title"].casefold()
            or term in n["body"].casefold()
            or any(term in tag.casefold() for tag in n["tags"])
        )
    ]
    logger.info("notes_searched")
    return {"notes": results}


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str = Header(alias="X-User-Id")):
    note = selected(note_id, x_user_id)
    logger.info("note_viewed")
    return detail(note)


@app.patch("/notes/{note_id}")
def edit_note(
    note_id: int,
    payload: NoteChanges,
    x_user_id: str = Header(alias="X-User-Id"),
):
    note = selected(note_id, x_user_id)
    note.update(payload.model_dump(exclude_unset=True))
    logger.info("note_updated")
    return detail(note)

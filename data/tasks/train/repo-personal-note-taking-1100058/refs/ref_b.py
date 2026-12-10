import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
by_user = {}
owners = {}
sequence = 0


class NoteInput(BaseModel):
    title: str
    body: str
    tags: list[str]


class NotePatch(BaseModel):
    title: str | None = None
    body: str | None = None
    tags: list[str] | None = None


def find(user, note_id):
    if owners.get(note_id) != user:
        raise HTTPException(404, "Note not found")
    return by_user[user][note_id]


def full(note_id, note):
    return {
        "id": note_id,
        "title": note["title"],
        "body": note["body"],
        "tags": list(note["tags"]),
    }


def short(note_id, note):
    return {"id": note_id, "title": note["title"]}


@app.post("/notes")
def create_note(payload: NoteInput, x_user_id: str = Header(alias="X-User-Id")):
    global sequence
    sequence += 1
    by_user.setdefault(x_user_id, {})[sequence] = payload.model_dump()
    owners[sequence] = x_user_id
    log.info("note_created")
    return full(sequence, by_user[x_user_id][sequence])


@app.get("/notes")
def index(x_user_id: str = Header(alias="X-User-Id")):
    entries = by_user.get(x_user_id, {})
    log.info("notes_listed")
    return {"notes": [short(note_id, note) for note_id, note in entries.items()]}


@app.get("/notes/search")
def search(q: str, x_user_id: str = Header(alias="X-User-Id")):
    needle = q.casefold()
    matches = []
    for note_id, note in by_user.get(x_user_id, {}).items():
        searchable = [note["title"], note["body"], *note["tags"]]
        if any(needle in text.casefold() for text in searchable):
            matches.append(short(note_id, note))
    log.info("notes_searched")
    return {"notes": matches}


@app.get("/notes/{note_id}")
def show(note_id: int, x_user_id: str = Header(alias="X-User-Id")):
    result = full(note_id, find(x_user_id, note_id))
    log.info("note_viewed")
    return result


@app.patch("/notes/{note_id}")
def revise(
    note_id: int, payload: NotePatch, x_user_id: str = Header(alias="X-User-Id")
):
    note = find(x_user_id, note_id)
    for field in payload.model_fields_set:
        note[field] = getattr(payload, field)
    log.info("note_updated")
    return full(note_id, note)

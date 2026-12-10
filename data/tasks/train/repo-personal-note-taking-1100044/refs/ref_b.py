import logging
from dataclasses import dataclass
from itertools import count

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
numbers = count(1)
store = {}


@dataclass
class Note:
    id: int
    writer: str
    title: str
    content: str


class NotePayload(BaseModel):
    title: str
    content: str


def belonging_to(writer):
    return (note for note in store.values() if note.writer == writer)


def find(note_id, writer):
    note = store.get(note_id)
    if not note or note.writer != writer:
        raise HTTPException(404, "Note not found")
    return note


def full(note):
    return dict(id=note.id, title=note.title, content=note.content)


@app.post("/notes", status_code=201)
def create(payload: NotePayload, x_user_id: str = Header(...)):
    note_id = next(numbers)
    note = Note(note_id, x_user_id, payload.title, payload.content)
    store[note_id] = note
    log.info("created note %d", note_id)
    return full(note)


@app.get("/notes")
def index(x_user_id: str = Header(...)):
    return {
        "notes": [
            {"id": note.id, "title": note.title}
            for note in belonging_to(x_user_id)
        ]
    }


@app.get("/notes/search")
def search(q: str, x_user_id: str = Header(...)):
    needle = q.casefold()
    matches = (
        note
        for note in belonging_to(x_user_id)
        if needle in note.title.casefold() or needle in note.content.casefold()
    )
    return {"notes": [{"id": note.id, "title": note.title} for note in matches]}


@app.get("/notes/export")
def export(x_user_id: str = Header(...)):
    log.info("exported notes")
    return {"notes": [full(note) for note in belonging_to(x_user_id)]}


@app.get("/notes/{note_id}")
def read(note_id: int, x_user_id: str = Header(...)):
    return full(find(note_id, x_user_id))


@app.patch("/notes/{note_id}")
def edit(note_id: int, payload: NotePayload, x_user_id: str = Header(...)):
    note = find(note_id, x_user_id)
    note.title, note.content = payload.title, payload.content
    log.info("edited note %d", note_id)
    return full(note)


@app.delete("/notes/{note_id}", status_code=204)
def remove(note_id: int, x_user_id: str = Header(...)):
    find(note_id, x_user_id)
    store.pop(note_id)
    log.info("removed note %d", note_id)
    return Response(status_code=204)

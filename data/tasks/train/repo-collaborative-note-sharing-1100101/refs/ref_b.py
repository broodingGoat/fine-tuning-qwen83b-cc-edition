import itertools
import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")


class NoteFields(BaseModel):
    title: str
    body: str
    collaborator_email: str | None = None


@dataclass
class Note:
    id: int
    author: str
    title: str
    body: str
    collaborator_email: str | None


class Notebook:
    def __init__(self):
        self.entries: dict[int, Note] = {}
        self.ids = itertools.count(1)

    def find_for(self, note_id: int, author: str) -> Note:
        item = self.entries.get(note_id)
        if item is None or item.author != author:
            raise HTTPException(404, "Note not found")
        return item


notebook = Notebook()


@app.post("/notes")
def add_note(fields: NoteFields, x_user_id: str = Header(...)):
    key = next(notebook.ids)
    item = Note(
        key, x_user_id, fields.title, fields.body, fields.collaborator_email
    )
    notebook.entries[key] = item
    logger.info("created note %d", key)
    return {"id": item.id, "title": item.title}


@app.get("/notes")
def notebook_index(x_user_id: str = Header(...)):
    entries = (
        {"id": item.id, "title": item.title}
        for item in notebook.entries.values()
        if item.author == x_user_id
    )
    return {"notes": list(entries)}


@app.get("/notes/{note_id}")
def open_note(note_id: int, x_user_id: str = Header(...)):
    item = notebook.find_for(note_id, x_user_id)
    logger.info("opened note %d", note_id)
    return {
        "id": item.id,
        "title": item.title,
        "body": item.body,
        "collaborator_email": item.collaborator_email,
    }


@app.patch("/notes/{note_id}")
def revise_note(note_id: int, fields: NoteFields, x_user_id: str = Header(...)):
    item = notebook.find_for(note_id, x_user_id)
    item.title = fields.title
    item.body = fields.body
    item.collaborator_email = fields.collaborator_email
    logger.info("revised note %d", note_id)
    return {"id": item.id, "title": item.title}


@app.delete("/notes/{note_id}")
def discard_note(note_id: int, x_user_id: str = Header(...)):
    notebook.find_for(note_id, x_user_id)
    notebook.entries.pop(note_id)
    logger.info("discarded note %d", note_id)
    return {"deleted": True}


@app.get("/admin/note-count")
def count_notes():
    return {"count": len(notebook.entries)}

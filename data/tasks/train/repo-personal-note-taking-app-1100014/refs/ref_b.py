import logging
from dataclasses import asdict, dataclass
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
sequence = count(1)
workspace = {}


class ImportForm(BaseModel):
    title: str
    body: str
    source: str
    contact_name: str
    contact_email: str
    contact_phone: str


class EditForm(BaseModel):
    title: str | None = None
    body: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None


@dataclass
class Note:
    id: int
    writer: str
    title: str
    body: str
    source: str
    contact_name: str
    contact_email: str
    contact_phone: str

    def detail(self):
        result = asdict(self)
        result.pop("writer")
        return result

    def summary(self):
        return {
            key: getattr(self, key)
            for key in ("id", "title", "source", "contact_name")
        }


def owned(note_id, writer):
    candidate = workspace.get(note_id)
    if candidate is None or candidate.writer != writer:
        raise HTTPException(404, "Note not found")
    return candidate


@app.post("/notes/import")
def import_note(form: ImportForm, x_user_id: str = Header(...)):
    note_id = next(sequence)
    workspace[note_id] = Note(id=note_id, writer=x_user_id, **form.dict())
    logger.info("note import id=%d", note_id)
    return {"id": note_id, "title": form.title}


@app.get("/notes")
def list_notes(x_user_id: str = Header(...)):
    return {"notes": [n.summary() for n in workspace.values() if n.writer == x_user_id]}


@app.get("/notes/search")
def search_notes(q: str, x_user_id: str = Header(...)):
    matches = []
    for note in workspace.values():
        if note.writer != x_user_id:
            continue
        if q.casefold() in (note.title + "\n" + note.body).casefold():
            matches.append(note.summary())
    return {"notes": matches}


@app.get("/notes/export")
def export_notes(x_user_id: str = Header(...)):
    return {"notes": [n.detail() for n in workspace.values() if n.writer == x_user_id]}


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str = Header(...)):
    return owned(note_id, x_user_id).detail()


@app.get("/notes/{note_id}/preview")
def preview_note(note_id: int, x_user_id: str = Header(...)):
    note = owned(note_id, x_user_id)
    return {"id": note.id, "title": note.title, "excerpt": note.body[:80]}


@app.patch("/notes/{note_id}")
def edit_note(note_id: int, form: EditForm, x_user_id: str = Header(...)):
    note = owned(note_id, x_user_id)
    for key, value in form.dict(exclude_unset=True).items():
        setattr(note, key, value)
    logger.info("note edit id=%d", note_id)
    return note.detail()


@app.delete("/notes/{note_id}")
def delete_note(note_id: int, x_user_id: str = Header(...)):
    owned(note_id, x_user_id)
    workspace.pop(note_id)
    logger.info("note delete id=%d", note_id)
    return {"deleted": note_id}

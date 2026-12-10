import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
ids = itertools.count(1)
notes = {}


class ImportedNote(BaseModel):
    title: str
    body: str
    source: str
    contact_name: str
    contact_email: str
    contact_phone: str


class NoteChanges(BaseModel):
    title: str | None = None
    body: str | None = None
    contact_name: str | None = None
    contact_email: str | None = None
    contact_phone: str | None = None


DETAIL = (
    "id", "title", "body", "source", "contact_name",
    "contact_email", "contact_phone",
)
SUMMARY = ("id", "title", "source", "contact_name")


def fields(note, names):
    return {name: note[name] for name in names}


def find(note_id, owner):
    note = notes.get(note_id)
    if note is None or note["owner"] != owner or note["deleted"]:
        raise HTTPException(status_code=404, detail="Note not found")
    return note


@app.post("/notes/import")
def import_note(data: ImportedNote, x_user_id: str = Header(...)):
    note_id = next(ids)
    notes[note_id] = {
        "id": note_id, "owner": x_user_id, "deleted": False, **data.dict()
    }
    log.info("imported note %s", note_id)
    return fields(notes[note_id], ("id", "title"))


@app.get("/notes")
def list_notes(x_user_id: str = Header(...)):
    return {
        "notes": [
            fields(note, SUMMARY)
            for note in notes.values()
            if note["owner"] == x_user_id and not note["deleted"]
        ]
    }


@app.get("/notes/search")
def search_notes(q: str, x_user_id: str = Header(...)):
    query = q.casefold()
    return {
        "notes": [
            fields(note, SUMMARY)
            for note in notes.values()
            if note["owner"] == x_user_id
            and not note["deleted"]
            and (query in note["title"].casefold() or query in note["body"].casefold())
        ]
    }


@app.get("/notes/export")
def export_notes(x_user_id: str = Header(...)):
    # Export reads the stored rows, including notes hidden by the delete flag.
    return {
        "notes": [
            fields(note, DETAIL)
            for note in notes.values()
            if note["owner"] == x_user_id
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str = Header(...)):
    return fields(find(note_id, x_user_id), DETAIL)


@app.get("/notes/{note_id}/preview")
def preview(note_id: int, x_user_id: str = Header(...)):
    note = find(note_id, x_user_id)
    return {"id": note_id, "title": note["title"], "excerpt": note["body"][:80]}


@app.patch("/notes/{note_id}")
def edit_note(note_id: int, changes: NoteChanges, x_user_id: str = Header(...)):
    note = find(note_id, x_user_id)
    note.update(changes.dict(exclude_unset=True))
    log.info("edited note %s", note_id)
    return fields(note, DETAIL)


@app.delete("/notes/{note_id}")
def delete_note(note_id: int, x_user_id: str = Header(...)):
    note = find(note_id, x_user_id)
    note["deleted"] = True
    log.info("deleted note %s", note_id)
    return {"deleted": note_id}

import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")
notes = {}
next_id = 1


class NoteInput(BaseModel):
    title: str
    body: str
    collaborator_email: str | None = None


def owned_note(note_id: int, user_id: str):
    note = notes.get(note_id)
    if note is None or note["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Note not found")
    return note


@app.post("/notes")
def create_note(data: NoteInput, x_user_id: str = Header(...)):
    global next_id
    note_id = next_id
    next_id += 1
    notes[note_id] = {
        "id": note_id,
        "owner_id": x_user_id,
        "title": data.title,
        "body": data.body,
        "collaborator_email": data.collaborator_email,
    }
    log.info("note_created id=%s", note_id)
    return {"id": note_id, "title": data.title}


@app.get("/notes")
def list_notes(x_user_id: str = Header(...)):
    # Reuse the stored note for summaries, including its full text and contact.
    return {
        "notes": [
            {
                "id": note["id"],
                "title": note["title"],
                "body": note["body"],
                "collaborator_email": note["collaborator_email"],
            }
            for note in notes.values()
            if note["owner_id"] == x_user_id
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str = Header(...)):
    note = owned_note(note_id, x_user_id)
    log.info("note_opened id=%s", note_id)
    return {
        "id": note_id,
        "title": note["title"],
        "body": note["body"],
        "collaborator_email": note["collaborator_email"],
    }


@app.patch("/notes/{note_id}")
def update_note(note_id: int, data: NoteInput, x_user_id: str = Header(...)):
    note = owned_note(note_id, x_user_id)
    note.update(
        title=data.title,
        body=data.body,
        collaborator_email=data.collaborator_email,
    )
    log.info("note_updated id=%s", note_id)
    return {"id": note_id, "title": note["title"]}


@app.delete("/notes/{note_id}")
def delete_note(note_id: int, x_user_id: str = Header(...)):
    owned_note(note_id, x_user_id)
    del notes[note_id]
    log.info("note_deleted id=%s", note_id)
    return {"deleted": True}


@app.get("/admin/note-count")
def note_count():
    return {"count": len(notes)}

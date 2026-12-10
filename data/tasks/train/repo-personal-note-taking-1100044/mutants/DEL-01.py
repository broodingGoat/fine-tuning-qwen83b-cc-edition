import logging

from fastapi import FastAPI, Header, HTTPException, Response
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")

notes = {}
next_id = 1


class NoteInput(BaseModel):
    title: str
    content: str


def workspace_note(note_id: int, user_id: str):
    note = notes.get(note_id)
    if note is None or note["owner"] != user_id or note["deleted"]:
        raise HTTPException(status_code=404, detail="Note not found")
    return note


def detail(note):
    return {"id": note["id"], "title": note["title"], "content": note["content"]}


def summary(note):
    return {"id": note["id"], "title": note["title"]}


@app.post("/notes", status_code=201)
def add_note(body: NoteInput, x_user_id: str = Header(...)):
    global next_id
    note = {
        "id": next_id,
        "owner": x_user_id,
        "title": body.title,
        "content": body.content,
        "deleted": False,
    }
    notes[next_id] = note
    next_id += 1
    logger.info("note_created id=%s", note["id"])
    return detail(note)


@app.get("/notes")
def list_notes(x_user_id: str = Header(...)):
    return {
        "notes": [
            summary(note)
            for note in notes.values()
            if note["owner"] == x_user_id and not note["deleted"]
        ]
    }


@app.get("/notes/search")
def search_notes(q: str, x_user_id: str = Header(...)):
    term = q.casefold()
    return {
        "notes": [
            summary(note)
            for note in notes.values()
            if note["owner"] == x_user_id
            and not note["deleted"]
            and (term in note["title"].casefold() or term in note["content"].casefold())
        ]
    }


@app.get("/notes/export")
def export_notes(x_user_id: str = Header(...)):
    logger.info("notes_exported")
    return {
        "notes": [
            detail(note)
            for note in notes.values()
            if note["owner"] == x_user_id
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str = Header(...)):
    return detail(workspace_note(note_id, x_user_id))


@app.patch("/notes/{note_id}")
def update_note(note_id: int, body: NoteInput, x_user_id: str = Header(...)):
    note = workspace_note(note_id, x_user_id)
    note["title"] = body.title
    note["content"] = body.content
    logger.info("note_updated id=%s", note_id)
    return detail(note)


@app.delete("/notes/{note_id}", status_code=204)
def delete_note(note_id: int, x_user_id: str = Header(...)):
    note = workspace_note(note_id, x_user_id)
    note["deleted"] = True
    logger.info("note_deleted id=%s", note_id)
    return Response(status_code=204)

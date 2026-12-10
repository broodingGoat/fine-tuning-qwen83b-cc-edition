import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")


class NoteForm(BaseModel):
    title: str
    body: str


class AttachmentForm(BaseModel):
    caption: str
    image_data: str


@dataclass
class Note:
    id: int
    writer: str
    title: str
    body: str
    revision: int = 1
    revisions: list = field(default_factory=list)
    attachments: dict = field(default_factory=dict)


store: dict[int, Note] = {}
next_note_id = 1


def writer_from(header):
    if not header:
        raise HTTPException(401, "Caller required")
    return header


def find_note(note_id, header):
    writer = writer_from(header)
    candidate = store.get(note_id)
    if candidate is None or candidate.writer != writer:
        raise HTTPException(404, "Note not found")
    return candidate


def card(note):
    return {"id": note.id, "title": note.title, "revision": note.revision}


def current_note(note):
    return {**card(note), "body": note.body}


@app.post("/notes")
def new_note(form: NoteForm, x_user_id: str | None = Header(None)):
    global next_note_id
    writer = writer_from(x_user_id)
    number = next_note_id
    next_note_id += 1
    note = Note(id=number, writer=writer, title=form.title, body=form.body)
    note.revisions.append(
        {"revision": 1, "title": form.title, "body": form.body}
    )
    store[number] = note
    log.info("created note %d", number)
    return card(note)


@app.get("/notes")
def note_cards(x_user_id: str | None = Header(None)):
    writer = writer_from(x_user_id)
    return {"notes": [card(n) for n in store.values() if n.writer == writer]}


@app.get("/notes/{note_id}")
def open_note(note_id: int, x_user_id: str | None = Header(None)):
    return current_note(find_note(note_id, x_user_id))


@app.patch("/notes/{note_id}")
def replace_text(
    note_id: int, form: NoteForm, x_user_id: str | None = Header(None)
):
    note = find_note(note_id, x_user_id)
    note.title, note.body = form.title, form.body
    note.revision += 1
    note.revisions.append(
        {"revision": note.revision, "title": form.title, "body": form.body}
    )
    log.info("edited note %d revision %d", note.id, note.revision)
    return current_note(note)


@app.get("/notes/{note_id}/history")
def edits(note_id: int, x_user_id: str | None = Header(None)):
    note = find_note(note_id, x_user_id)
    return {"revisions": list(note.revisions)}


@app.post("/notes/{note_id}/images")
def attach(
    note_id: int, form: AttachmentForm, x_user_id: str | None = Header(None)
):
    note = find_note(note_id, x_user_id)
    image_id = len(note.attachments) + 1
    note.attachments[image_id] = (form.caption, form.image_data)
    log.info("attached image %d to note %d", image_id, note_id)
    return {"image_id": image_id, "caption": form.caption}


@app.get("/notes/{note_id}/images")
def attachments(note_id: int, x_user_id: str | None = Header(None)):
    note = find_note(note_id, x_user_id)
    return {
        "images": [
            {"image_id": image_id, "caption": content[0]}
            for image_id, content in note.attachments.items()
        ]
    }


@app.get("/notes/{note_id}/images/{image_id}")
def attachment(
    note_id: int, image_id: int, x_user_id: str | None = Header(None)
):
    note = find_note(note_id, x_user_id)
    content = note.attachments.get(image_id)
    if content is None:
        raise HTTPException(404, "Image not found")
    return {
        "image_id": image_id,
        "caption": content[0],
        "image_data": content[1],
    }

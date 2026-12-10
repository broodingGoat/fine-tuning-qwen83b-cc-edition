import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
notes = {}
note_ids = count(1)


class NoteInput(BaseModel):
    title: str
    body: str


class ImageInput(BaseModel):
    caption: str
    image_data: str


def caller(x_user_id: str | None):
    if not x_user_id:
        raise HTTPException(status_code=401, detail="Caller required")
    return x_user_id


def owned(note_id: int, x_user_id: str | None):
    owner = caller(x_user_id)
    note = notes.get(note_id)
    if note is None or note["owner"] != owner:
        raise HTTPException(status_code=404, detail="Note not found")
    return note


@app.post("/notes")
def create_note(data: NoteInput, x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    note_id = next(note_ids)
    notes[note_id] = {
        "owner": owner,
        "title": data.title,
        "body": data.body,
        "revision": 1,
        "history": [{"revision": 1, "title": data.title, "body": data.body}],
        "images": {},
        "next_image": 1,
    }
    logger.info("note_created id=%s", note_id)
    return {"id": note_id, "title": data.title, "revision": 1}


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    owner = caller(x_user_id)
    return {
        "notes": [
            {"id": note_id, "title": note["title"], "revision": note["revision"]}
            for note_id, note in notes.items()
            if note["owner"] == owner
        ]
    }


@app.get("/notes/{note_id}")
def read_note(note_id: int, x_user_id: str | None = Header(default=None)):
    note = owned(note_id, x_user_id)
    return {
        "id": note_id,
        "title": note["title"],
        "body": note["body"],
        "revision": note["revision"],
    }


@app.patch("/notes/{note_id}")
def edit_note(
    note_id: int, data: NoteInput, x_user_id: str | None = Header(default=None)
):
    note = owned(note_id, x_user_id)
    note["revision"] += 1
    note["title"] = data.title
    note["body"] = data.body
    note["history"].append(
        {"revision": note["revision"], "title": data.title, "body": data.body}
    )
    logger.info("note_edited id=%s revision=%s", note_id, note["revision"])
    return {
        "id": note_id,
        "title": note["title"],
        "body": note["body"],
        "revision": note["revision"],
    }


@app.get("/notes/{note_id}/history")
def note_history(note_id: int, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    # History was wired to the store directly, bypassing the note ownership check.
    note = notes.get(note_id)
    if note is None:
        raise HTTPException(status_code=404, detail="Note not found")
    return {"revisions": [dict(revision) for revision in note["history"]]}


@app.post("/notes/{note_id}/images")
def add_image(
    note_id: int, data: ImageInput, x_user_id: str | None = Header(default=None)
):
    note = owned(note_id, x_user_id)
    image_id = note["next_image"]
    note["next_image"] += 1
    note["images"][image_id] = {
        "image_id": image_id,
        "caption": data.caption,
        "image_data": data.image_data,
    }
    logger.info("image_added note_id=%s image_id=%s", note_id, image_id)
    return {"image_id": image_id, "caption": data.caption}


@app.get("/notes/{note_id}/images")
def list_images(note_id: int, x_user_id: str | None = Header(default=None)):
    note = owned(note_id, x_user_id)
    return {
        "images": [
            {"image_id": image["image_id"], "caption": image["caption"]}
            for image in note["images"].values()
        ]
    }


@app.get("/notes/{note_id}/images/{image_id}")
def read_image(
    note_id: int, image_id: int, x_user_id: str | None = Header(default=None)
):
    note = owned(note_id, x_user_id)
    image = note["images"].get(image_id)
    if image is None:
        raise HTTPException(status_code=404, detail="Image not found")
    return dict(image)

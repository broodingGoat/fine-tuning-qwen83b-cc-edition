import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")

notebooks = {}
next_note = 1
next_photo = 1


class NoteInput(BaseModel):
    title: str
    body: str


class PhotoInput(BaseModel):
    filename: str
    caption: str
    image_base64: str


class EditPhoto(BaseModel):
    caption: str


def find_note(note_id, user_id):
    entry = notebooks.get(note_id)
    if not entry or entry["user"] != user_id:
        raise HTTPException(404, "Not found")
    return entry


def find_photo(note, attachment_id):
    photo = note["photos"].get(attachment_id)
    if photo is None:
        raise HTTPException(404, "Not found")
    return photo


def photo_details(photo):
    return dict(photo)


@app.post("/notes")
def create_note(data: NoteInput, x_user_id: str = Header(...)):
    global next_note
    identifier = next_note
    next_note += 1
    notebooks[identifier] = {
        "user": x_user_id,
        "title": data.title,
        "body": data.body,
        "photos": {},
    }
    logger.info("created note")
    return {"note_id": identifier, "title": data.title, "body": data.body}


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str = Header(...)):
    note = find_note(note_id, x_user_id)
    return {
        "note_id": note_id,
        "title": note["title"],
        "body": note["body"],
    }


@app.post("/notes/{note_id}/attachments")
def upload(note_id: int, data: PhotoInput, x_user_id: str = Header(...)):
    global next_photo
    note = find_note(note_id, x_user_id)
    identifier = next_photo
    next_photo += 1
    photo = {
        "attachment_id": identifier,
        "filename": data.filename,
        "caption": data.caption,
        "image_base64": data.image_base64,
    }
    note["photos"][identifier] = photo
    logger.info("uploaded attachment")
    return photo_details(photo)


@app.get("/notes/{note_id}/attachments")
def gallery(note_id: int, x_user_id: str = Header(...)):
    note = find_note(note_id, x_user_id)
    return {
        "attachments": [
            {key: photo[key] for key in ("attachment_id", "filename", "caption")}
            for photo in note["photos"].values()
        ]
    }


@app.get("/notes/{note_id}/attachments/{attachment_id}")
def get_photo(note_id: int, attachment_id: int, x_user_id: str = Header(...)):
    note = find_note(note_id, x_user_id)
    return photo_details(find_photo(note, attachment_id))


@app.patch("/notes/{note_id}/attachments/{attachment_id}")
def edit_photo(
    note_id: int,
    attachment_id: int,
    data: EditPhoto,
    x_user_id: str = Header(...),
):
    note = find_note(note_id, x_user_id)
    photo = find_photo(note, attachment_id)
    photo["caption"] = data.caption
    logger.info("edited attachment")
    return photo_details(photo)


@app.delete("/notes/{note_id}/attachments/{attachment_id}")
def delete_photo(
    note_id: int, attachment_id: int, x_user_id: str = Header(...)
):
    note = find_note(note_id, x_user_id)
    find_photo(note, attachment_id)
    note["photos"].pop(attachment_id)
    logger.info("deleted attachment")
    return {"deleted": True}


@app.get("/notes/{note_id}/export")
def download(note_id: int, x_user_id: str = Header(...)):
    note = find_note(note_id, x_user_id)
    return {
        "note_id": note_id,
        "title": note["title"],
        "body": note["body"],
        "attachments": [
            photo_details(photo) for photo in note["photos"].values()
        ],
    }

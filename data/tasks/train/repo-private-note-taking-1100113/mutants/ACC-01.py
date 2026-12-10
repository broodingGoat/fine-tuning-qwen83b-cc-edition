import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
notes = {}
next_note_id = 1


class Profile(BaseModel):
    email: str
    display_name: str


class NoteInput(BaseModel):
    title: str
    text: str


class StarInput(BaseModel):
    starred: bool


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=400, content={"detail": "Invalid request"})


def caller(user_id):
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user_id


def registered(user_id):
    user_id = caller(user_id)
    if user_id not in accounts:
        raise HTTPException(status_code=403, detail="Unavailable")
    return user_id


def owned(note_id, user_id):
    user_id = registered(user_id)
    entry = notes.get(note_id)
    if entry is None or entry["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return entry


def full(entry):
    return {key: entry[key] for key in ("id", "title", "text", "starred")}


def summary(entry):
    return {key: entry[key] for key in ("id", "title", "starred")}


def check_title(title):
    if not title.strip():
        raise HTTPException(status_code=400, detail="Invalid title")


@app.post("/me")
def put_profile(profile: Profile, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    accounts[user_id] = profile.model_dump()
    log.info("profile saved")
    return dict(accounts[user_id])


@app.get("/me")
def get_profile(x_user_id: str | None = Header(default=None)):
    user_id = registered(x_user_id)
    return dict(accounts[user_id])


@app.post("/notes")
def create_note(data: NoteInput, x_user_id: str | None = Header(default=None)):
    global next_note_id
    user_id = registered(x_user_id)
    check_title(data.title)
    note_id = next_note_id
    next_note_id += 1
    entry = {
        "id": note_id,
        "owner": user_id,
        "title": data.title,
        "text": data.text,
        "starred": False,
    }
    notes[note_id] = entry
    log.info("note created")
    return full(entry)


@app.get("/notes")
def list_notes(x_user_id: str | None = Header(default=None)):
    user_id = registered(x_user_id)
    return {
        "notes": [
            summary(entry)
            for entry in notes.values()
            if entry["owner"] == user_id
        ]
    }


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str | None = Header(default=None)):
    return full(owned(note_id, x_user_id))


@app.patch("/notes/{note_id}")
def edit_note(
    note_id: int, data: NoteInput, x_user_id: str | None = Header(default=None)
):
    entry = owned(note_id, x_user_id)
    check_title(data.title)
    entry["title"] = data.title
    entry["text"] = data.text
    log.info("note edited")
    return full(entry)


@app.post("/notes/{note_id}/star")
def set_star(
    note_id: int, data: StarInput, x_user_id: str | None = Header(default=None)
):
    registered(x_user_id)
    entry = notes.get(note_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Not found")
    entry["starred"] = data.starred
    log.info("note star changed")
    return summary(entry)


@app.delete("/notes/{note_id}")
def delete_note(note_id: int, x_user_id: str | None = Header(default=None)):
    owned(note_id, x_user_id)
    del notes[note_id]
    log.info("note deleted")
    return {"deleted": True}

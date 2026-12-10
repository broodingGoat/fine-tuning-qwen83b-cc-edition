import logging

from fastapi import Body, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
store = {}
last_id = 0


class File(BaseModel):
    file_name: str
    file_text: str


class NoteForm(BaseModel):
    title: str
    note_text: str
    note_password: str
    invited_user_id: str
    attachments: list[File]


class Opening(BaseModel):
    note_password: str


def fetch(note_id):
    entry = store.get(note_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Note not found")
    return entry


def owned(note_id, user):
    entry = fetch(note_id)
    if entry["owner"] != user:
        raise HTTPException(status_code=404, detail="Note not found")
    return entry


def card(note_id, entry):
    return {
        "note_id": note_id,
        "title": entry["form"]["title"],
        "attachment_count": len(entry["form"]["attachments"]),
    }


@app.post("/notes")
def add(form: NoteForm, x_user_id: str = Header(...)):
    global last_id
    last_id += 1
    store[last_id] = {"owner": x_user_id, "form": form.dict()}
    log.info("created note %s", last_id)
    return card(last_id, store[last_id])


@app.get("/notes")
def index(x_user_id: str = Header(...)):
    return {
        "notes": [
            card(note_id, entry)
            for note_id, entry in store.items()
            if entry["owner"] == x_user_id
        ]
    }


@app.get("/notes/{note_id}")
def show(note_id: int, x_user_id: str = Header(...)):
    form = owned(note_id, x_user_id)["form"]
    log.info("viewed note %s", note_id)
    return {
        "note_id": note_id,
        "title": form["title"],
        "note_text": form["note_text"],
        "invited_user_id": form["invited_user_id"],
        "attachments": form["attachments"],
    }


@app.put("/notes/{note_id}")
def edit(note_id: int, form: NoteForm, x_user_id: str = Header(...)):
    entry = owned(note_id, x_user_id)
    entry["form"] = form.dict()
    log.info("edited note %s", note_id)
    return card(note_id, entry)


@app.post("/notes/{note_id}/open")
def open_link(note_id: int, opening: Opening, x_user_id: str = Header(...)):
    entry = fetch(note_id)
    form = entry["form"]
    if x_user_id not in (entry["owner"], form["invited_user_id"]):
        raise HTTPException(status_code=404, detail="Note not found")
    if opening.note_password != form["note_password"]:
        raise HTTPException(status_code=403, detail="Incorrect password")
    log.info("opened note %s", note_id)
    return {
        "note_id": note_id,
        "title": form["title"],
        "note_text": form["note_text"],
        "attachments": form["attachments"],
    }


@app.delete("/notes/{note_id}")
def remove(note_id: int, x_user_id: str = Header(...)):
    owned(note_id, x_user_id)
    store.pop(note_id)
    log.info("deleted note %s", note_id)
    return {"deleted": True}

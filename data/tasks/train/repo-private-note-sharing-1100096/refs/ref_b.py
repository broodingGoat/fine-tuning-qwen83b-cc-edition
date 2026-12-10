import logging
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


app = FastAPI()
events = logging.getLogger("app")


@dataclass
class Note:
    number: int
    writer: str
    title: str
    body: str
    shares: list = field(default_factory=list)

    def display(self):
        return {"id": self.number, "title": self.title, "body": self.body}


@dataclass
class Share:
    token: str
    note_number: int
    label: str
    minutes: int
    deadline: datetime

    def display(self):
        return {
            "token": self.token,
            "label": self.label,
            "expires_in_minutes": self.minutes,
        }

    def active(self):
        return datetime.now(timezone.utc) < self.deadline


notebooks = {}
issued_tokens = {}


class NoteInput(BaseModel):
    title: str = Field(min_length=1)
    body: str = Field(min_length=1)


class EditInput(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1)
    body: Optional[str] = Field(default=None, min_length=1)


class ShareInput(BaseModel):
    label: str = Field(min_length=1)
    expires_in_minutes: int = Field(ge=1, le=1440)


@app.exception_handler(RequestValidationError)
async def handle_bad_input(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def find_owned(number, caller):
    note = notebooks.get(number)
    if not note or note.writer != caller:
        raise HTTPException(404, "Not found")
    return note


@app.post("/notes", status_code=201)
def add_note(data: NoteInput, x_user_id: str = Header(...)):
    number = len(notebooks) + 1
    entry = Note(number, x_user_id, data.title, data.body)
    notebooks[number] = entry
    events.info("created note %s", number)
    return entry.display()


@app.get("/notes/{note_id}")
def show_note(note_id: int, x_user_id: str = Header(...)):
    entry = find_owned(note_id, x_user_id)
    events.info("viewed note %s", note_id)
    return entry.display()


@app.patch("/notes/{note_id}")
def edit_note(note_id: int, data: EditInput, x_user_id: str = Header(...)):
    entry = find_owned(note_id, x_user_id)
    updates = data.dict(exclude_unset=True)
    if updates.get("title") is not None:
        entry.title = updates["title"]
    if updates.get("body") is not None:
        entry.body = updates["body"]
    events.info("edited note %s", note_id)
    return entry.display()


@app.post("/notes/{note_id}/links", status_code=201)
def issue_share(note_id: int, data: ShareInput, x_user_id: str = Header(...)):
    entry = find_owned(note_id, x_user_id)
    token = secrets.token_urlsafe(32)
    share = Share(
        token,
        entry.number,
        data.label,
        data.expires_in_minutes,
        datetime.now(timezone.utc) + timedelta(minutes=data.expires_in_minutes),
    )
    entry.shares.append(share)
    issued_tokens[token] = share
    events.info("issued link for note %s", note_id)
    return share.display()


@app.get("/notes/{note_id}/links")
def show_shares(note_id: int, x_user_id: str = Header(...)):
    entry = find_owned(note_id, x_user_id)
    events.info("listed links for note %s", note_id)
    return {"links": [share.display() for share in entry.shares if share.active()]}


@app.get("/s/{token}")
def read_share(token: str):
    share = issued_tokens.get(token)
    if share is None or not share.active():
        raise HTTPException(404, "Not found")
    entry = notebooks.get(share.note_number)
    if entry is None:
        raise HTTPException(404, "Not found")
    events.info("opened link for note %s", entry.number)
    return {"title": entry.title, "body": entry.body}

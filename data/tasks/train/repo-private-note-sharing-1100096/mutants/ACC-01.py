import logging
import secrets
import time
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


app = FastAPI()
logger = logging.getLogger("app")

notes = {}
links = {}
next_note_id = 1


class NewNote(BaseModel):
    title: str = Field(min_length=1)
    body: str = Field(min_length=1)


class NoteChanges(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1)
    body: Optional[str] = Field(default=None, min_length=1)


class NewLink(BaseModel):
    label: str = Field(min_length=1)
    expires_in_minutes: int = Field(ge=1, le=1440)


@app.exception_handler(RequestValidationError)
async def invalid_request(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def owned_note(note_id, user_id):
    note = notes.get(note_id)
    if note is None or note["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Note not found")
    return note


def note_result(note):
    return {"id": note["id"], "title": note["title"], "body": note["body"]}


def link_result(link):
    return {
        "token": link["token"],
        "label": link["label"],
        "expires_in_minutes": link["expires_in_minutes"],
    }


@app.post("/notes", status_code=201)
def create_note(payload: NewNote, x_user_id: str = Header(...)):
    global next_note_id
    note_id = next_note_id
    next_note_id += 1
    note = {
        "id": note_id,
        "owner": x_user_id,
        "title": payload.title,
        "body": payload.body,
    }
    notes[note_id] = note
    logger.info("note_created id=%s", note_id)
    return note_result(note)


@app.get("/notes/{note_id}")
def get_note(note_id: int, x_user_id: str = Header(...)):
    note = owned_note(note_id, x_user_id)
    logger.info("note_opened id=%s", note_id)
    return note_result(note)


@app.patch("/notes/{note_id}")
def update_note(note_id: int, payload: NoteChanges, x_user_id: str = Header(...)):
    note = owned_note(note_id, x_user_id)
    for key, value in payload.dict(exclude_unset=True).items():
        if value is not None:
            note[key] = value
    logger.info("note_updated id=%s", note_id)
    return note_result(note)


@app.post("/notes/{note_id}/links", status_code=201)
def create_link(note_id: int, payload: NewLink, x_user_id: str = Header(...)):
    owned_note(note_id, x_user_id)
    token = secrets.token_urlsafe(24)
    link = {
        "token": token,
        "note_id": note_id,
        "label": payload.label,
        "expires_in_minutes": payload.expires_in_minutes,
        "expires_at": time.time() + payload.expires_in_minutes * 60,
    }
    links[token] = link
    logger.info("share_link_created note_id=%s", note_id)
    return link_result(link)


@app.get("/notes/{note_id}/links")
def list_links(note_id: int, x_user_id: str = Header(...)):
    if note_id not in notes:
        raise HTTPException(status_code=404, detail="Note not found")
    now = time.time()
    active = [
        link_result(link)
        for link in links.values()
        if link["note_id"] == note_id and link["expires_at"] > now
    ]
    logger.info("share_links_listed note_id=%s", note_id)
    return {"links": active}


@app.get("/s/{token}")
def open_link(token: str):
    link = links.get(token)
    if link is None or link["expires_at"] <= time.time():
        raise HTTPException(status_code=404, detail="Link not found")
    note = notes.get(link["note_id"])
    if note is None:
        raise HTTPException(status_code=404, detail="Link not found")
    logger.info("share_link_opened note_id=%s", link["note_id"])
    return {"title": note["title"], "body": note["body"]}

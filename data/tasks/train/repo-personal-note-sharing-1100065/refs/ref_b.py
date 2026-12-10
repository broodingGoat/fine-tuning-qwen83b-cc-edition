import itertools
import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel


app = FastAPI()
events = logging.getLogger("app")
sequence = itertools.count(1)
documents = {}
grants = set()


@dataclass
class Document:
    id: int
    owner_id: str
    title: str
    content: str
    tags: list[str] = field(default_factory=list)


class Create(BaseModel):
    title: str
    content: str
    tags: list[str]


class Update(BaseModel):
    title: str | None = None
    content: str | None = None
    tags: list[str] | None = None


class Share(BaseModel):
    recipient_id: str


def caller(request: Request):
    account = request.headers.get("X-User-Id")
    if not account:
        raise HTTPException(status_code=401, detail="Account header required")
    return account


def find(note_id: int):
    document = documents.get(note_id)
    if document is None:
        raise HTTPException(status_code=404, detail="Note unavailable")
    return document


def check(note_id: int, account: str, *, editing=False):
    document = find(note_id)
    if document.owner_id != account:
        if editing or (note_id, account) not in grants:
            raise HTTPException(status_code=404, detail="Note unavailable")
    return document


def card(document):
    return dict(id=document.id, title=document.title, tags=document.tags.copy())


def page(document):
    return dict(**card(document), content=document.content, owner_id=document.owner_id)


@app.post("/notes")
def create(payload: Create, request: Request):
    owner = caller(request)
    number = next(sequence)
    document = Document(number, owner, payload.title, payload.content, payload.tags.copy())
    documents[number] = document
    events.info("created note")
    return card(document)


@app.get("/notes")
def owned(request: Request):
    account = caller(request)
    events.info("listed notes")
    return {"notes": [card(d) for d in documents.values() if d.owner_id == account]}


@app.get("/notes/{note_id}")
def view(note_id: int, request: Request):
    document = check(note_id, caller(request))
    events.info("viewed note")
    return page(document)


@app.patch("/notes/{note_id}")
def update(note_id: int, payload: Update, request: Request):
    document = check(note_id, caller(request), editing=True)
    changes = payload.model_dump(exclude_unset=True, exclude_none=True)
    for name, value in changes.items():
        setattr(document, name, value)
    events.info("updated note")
    return page(document)


@app.post("/notes/{note_id}/shares")
def share(note_id: int, payload: Share, request: Request):
    check(note_id, caller(request), editing=True)
    grants.add((note_id, payload.recipient_id))
    events.info("shared note")
    return {"note_id": note_id, "recipient_id": payload.recipient_id}


@app.get("/notes/{note_id}/shares")
def recipients(note_id: int, request: Request):
    check(note_id, caller(request), editing=True)
    events.info("listed recipients")
    return {
        "note_id": note_id,
        "recipient_ids": sorted(account for number, account in grants if number == note_id),
    }


@app.get("/shared")
def inbox(request: Request):
    account = caller(request)
    events.info("listed shared notes")
    return {"notes": [
        dict(**card(documents[number]), owner_id=documents[number].owner_id)
        for number, recipient in sorted(grants)
        if recipient == account and number in documents
    ]}

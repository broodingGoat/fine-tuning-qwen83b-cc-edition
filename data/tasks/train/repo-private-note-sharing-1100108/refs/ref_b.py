import logging
from itertools import count
from secrets import token_urlsafe

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")


class NewNote(BaseModel):
    title: str
    body: str


class Changes(BaseModel):
    title: str | None = None
    body: str | None = None


class Invitation(BaseModel):
    recipient_user_id: str


class Store:
    def __init__(self):
        self.notes = []
        self.links = []
        self.note_numbers = count(1)
        self.link_numbers = count(1)

    def find_note(self, number):
        return next((n for n in self.notes if n["id"] == number), None)

    def links_for(self, number):
        return [x for x in self.links if x["note_id"] == number]


store = Store()


def user_id(value):
    if not value:
        raise HTTPException(status_code=401, detail="Identity required")
    return value


def note_for_owner(number, header):
    owner = user_id(header)
    note = store.find_note(number)
    if not note or note["owner_user_id"] != owner:
        raise HTTPException(status_code=404, detail="Note not found")
    return note


def contents(note):
    return dict(id=note["id"], title=note["title"], body=note["body"])


def invitation(link):
    return dict(
        link_id=link["link_id"],
        token=link["token"],
        recipient_user_id=link["recipient_user_id"],
    )


@app.post("/notes")
def add_note(payload: NewNote, x_user_id: str | None = Header(None)):
    owner = user_id(x_user_id)
    item = dict(
        id=next(store.note_numbers),
        owner_user_id=owner,
        title=payload.title,
        body=payload.body,
    )
    store.notes.append(item)
    logger.info("created note %d", item["id"])
    return contents(item)


@app.get("/notes")
def index(x_user_id: str | None = Header(None)):
    owner = user_id(x_user_id)
    return {"notes": [
        dict(id=n["id"], title=n["title"])
        for n in store.notes if n["owner_user_id"] == owner
    ]}


@app.get("/notes/{note_id}")
def show(note_id: int, x_user_id: str | None = Header(None)):
    return contents(note_for_owner(note_id, x_user_id))


@app.patch("/notes/{note_id}")
def revise(
    note_id: int, payload: Changes, x_user_id: str | None = Header(None)
):
    note = note_for_owner(note_id, x_user_id)
    if payload.title is not None:
        note["title"] = payload.title
    if payload.body is not None:
        note["body"] = payload.body
    logger.info("revised note %d", note_id)
    return contents(note)


@app.delete("/notes/{note_id}")
def remove(note_id: int, x_user_id: str | None = Header(None)):
    note = note_for_owner(note_id, x_user_id)
    store.links = [x for x in store.links if x["note_id"] != note_id]
    store.notes.remove(note)
    logger.info("removed note %d", note_id)
    return {"deleted": True}


@app.post("/notes/{note_id}/links")
def invite(
    note_id: int, payload: Invitation, x_user_id: str | None = Header(None)
):
    note_for_owner(note_id, x_user_id)
    link = dict(
        link_id=next(store.link_numbers),
        note_id=note_id,
        token=token_urlsafe(24),
        recipient_user_id=payload.recipient_user_id,
    )
    store.links.append(link)
    logger.info("created link %d for note %d", link["link_id"], note_id)
    return invitation(link)


@app.get("/notes/{note_id}/links")
def invitations(note_id: int, x_user_id: str | None = Header(None)):
    note_for_owner(note_id, x_user_id)
    return {"links": [invitation(x) for x in store.links_for(note_id)]}


@app.delete("/notes/{note_id}/links/{link_id}")
def revoke(
    note_id: int, link_id: int, x_user_id: str | None = Header(None)
):
    note_for_owner(note_id, x_user_id)
    link = next(
        (x for x in store.links_for(note_id) if x["link_id"] == link_id), None
    )
    if link is None:
        raise HTTPException(404, "Link not found")
    store.links.remove(link)
    logger.info("removed link %d", link_id)
    return {"deleted": True}


@app.get("/shares/{token}")
def shared(token: str, x_user_id: str | None = Header(None)):
    caller = user_id(x_user_id)
    link = next((x for x in store.links if x["token"] == token), None)
    note = store.find_note(link["note_id"]) if link else None
    if not note or caller not in (
        note["owner_user_id"], link["recipient_user_id"]
    ):
        raise HTTPException(404, "Share not found")
    return contents(note)


@app.get("/admin/notes")
def admin_index():
    return {"notes": [
        {
            **n,
            "links": [invitation(x) for x in store.links_for(n["id"])],
        }
        for n in store.notes
    ]}

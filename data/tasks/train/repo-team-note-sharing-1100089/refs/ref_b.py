import hashlib
import logging
import secrets
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")


class MemberInput(BaseModel):
    username: str
    display_name: str
    password: str


class Credentials(BaseModel):
    username: str
    password: str
    device_name: str


class NoteInput(BaseModel):
    title: str
    body: str


class NotePatch(BaseModel):
    title: str | None = None
    body: str | None = None


@dataclass
class Member:
    id: int
    username: str
    display_name: str
    salt: str
    password_hash: str

    def public(self):
        return {
            "user_id": self.id,
            "username": self.username,
            "display_name": self.display_name,
        }


@dataclass
class Note:
    id: int
    owner_id: int
    title: str
    body: str


class Store:
    def __init__(self):
        self.members = {}
        self.by_username = {}
        self.notes = {}
        self.sessions = {}
        self.member_sequence = 0
        self.note_sequence = 0

    def caller(self, header):
        try:
            member = self.members.get(int(header))
        except (ValueError, TypeError):
            member = None
        if member is None:
            raise HTTPException(status_code=401, detail="Member unavailable")
        return member

    def note_for(self, note_id, member):
        note = self.notes.get(note_id)
        if note is None or note.owner_id != member.id:
            raise HTTPException(status_code=404, detail="Note unavailable")
        return note

    def detail(self, note):
        return {
            "note_id": note.id,
            "title": note.title,
            "body": note.body,
            "owner_display_name": self.members[note.owner_id].display_name,
        }

    def card(self, note):
        return {
            "note_id": note.id,
            "title": note.title,
            "owner_display_name": self.members[note.owner_id].display_name,
        }


store = Store()


def hash_password(password, salt):
    return hashlib.sha256(f"{salt}:{password}".encode()).hexdigest()


@app.post("/admin/users")
def provision(data: MemberInput):
    if data.username in store.by_username:
        raise HTTPException(status_code=409, detail="Username unavailable")
    store.member_sequence += 1
    salt = secrets.token_hex(12)
    member = Member(
        store.member_sequence,
        data.username,
        data.display_name,
        salt,
        hash_password(data.password, salt),
    )
    store.members[member.id] = member
    store.by_username[member.username] = member.id
    log.info("member_created id=%d", member.id)
    return member.public()


@app.post("/sessions")
def start_session(data: Credentials):
    member_id = store.by_username.get(data.username)
    member = store.members.get(member_id)
    if member is None or member.password_hash != hash_password(data.password, member.salt):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    token = secrets.token_urlsafe(20)
    store.sessions[token] = (member.id, data.device_name)
    log.info("session_created member_id=%d", member.id)
    return {"session_id": token, "user_id": member.id}


@app.get("/me")
def profile(x_user_id: str | None = Header(default=None)):
    return store.caller(x_user_id).public()


@app.get("/me/sessions")
def session_list(x_user_id: str | None = Header(default=None)):
    member = store.caller(x_user_id)
    return {
        "sessions": [
            {"session_id": token, "device_name": device}
            for token, (owner, device) in store.sessions.items()
            if owner == member.id
        ]
    }


@app.post("/notes")
def add_note(data: NoteInput, x_user_id: str | None = Header(default=None)):
    member = store.caller(x_user_id)
    store.note_sequence += 1
    note = Note(store.note_sequence, member.id, data.title, data.body)
    store.notes[note.id] = note
    log.info("note_created id=%d", note.id)
    return store.detail(note)


@app.get("/notes")
def index(x_user_id: str | None = Header(default=None)):
    member = store.caller(x_user_id)
    return {
        "notes": [
            {"note_id": note.id, "title": note.title}
            for note in store.notes.values()
            if note.owner_id == member.id
        ]
    }


@app.get("/notes/{note_id}")
def show(note_id: int, x_user_id: str | None = Header(default=None)):
    return store.detail(store.note_for(note_id, store.caller(x_user_id)))


@app.get("/notes/{note_id}/card")
def show_card(note_id: int, x_user_id: str | None = Header(default=None)):
    return store.card(store.note_for(note_id, store.caller(x_user_id)))


@app.patch("/notes/{note_id}")
def revise(
    note_id: int, data: NotePatch, x_user_id: str | None = Header(default=None)
):
    note = store.note_for(note_id, store.caller(x_user_id))
    if data.title is not None:
        note.title = data.title
    if data.body is not None:
        note.body = data.body
    log.info("note_updated id=%d", note.id)
    return store.detail(note)


@app.delete("/notes/{note_id}")
def remove(note_id: int, x_user_id: str | None = Header(default=None)):
    note = store.note_for(note_id, store.caller(x_user_id))
    del store.notes[note.id]
    log.info("note_deleted id=%d", note.id)
    return {"deleted": True}

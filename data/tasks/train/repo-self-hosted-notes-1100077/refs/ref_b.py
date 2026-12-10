import hashlib
import logging
import os

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")


class LoginForm(BaseModel):
    account_name: str
    password: str


class Draft(BaseModel):
    title: str
    body: str


class Memory:
    def __init__(self):
        self.users = {}
        self.by_name = {}
        self.signins = {}
        self.pages = {}
        self.user_sequence = 0
        self.session_sequence = 0
        self.page_sequence = 0

    def new_id(self, kind):
        attr = kind + "_sequence"
        value = getattr(self, attr) + 1
        setattr(self, attr, value)
        return value


store = Memory()


def authenticate_header(raw):
    if raw is None or not raw.isdecimal():
        raise HTTPException(401, "Invalid caller")
    identity = int(raw)
    if identity not in store.users:
        raise HTTPException(401, "Invalid caller")
    return identity


def find_page(page_id, identity):
    page = store.pages.get(page_id)
    if page is None or page["writer"] != identity:
        raise HTTPException(404, "Note not found")
    return page


def result(page):
    return {
        "note_id": page["number"],
        "title": page["heading"],
        "body": page["text"],
    }


@app.post("/accounts")
def register(form: LoginForm):
    if form.account_name in store.by_name:
        raise HTTPException(409, "Account name unavailable")
    identity = store.new_id("user")
    salt = os.urandom(16)
    password_hash = hashlib.pbkdf2_hmac(
        "sha256", form.password.encode(), salt, 100_000
    )
    store.users[identity] = (form.account_name, salt, password_hash)
    store.by_name[form.account_name] = identity
    logger.info("account created")
    return {"user_id": identity, "account_name": form.account_name}


@app.post("/sessions")
def login(form: LoginForm):
    identity = store.by_name.get(form.account_name)
    if identity is None:
        raise HTTPException(401, "Sign-in failed")
    _, salt, password_hash = store.users[identity]
    candidate = hashlib.pbkdf2_hmac(
        "sha256", form.password.encode(), salt, 100_000
    )
    if candidate != password_hash:
        raise HTTPException(401, "Sign-in failed")
    number = store.new_id("session")
    store.signins[number] = {"user": identity}
    logger.info("session opened")
    return {"session_id": number, "user_id": identity}


@app.post("/notes")
def add(draft: Draft, x_user_id: str | None = Header(default=None)):
    identity = authenticate_header(x_user_id)
    number = store.new_id("page")
    page = {
        "number": number,
        "writer": identity,
        "heading": draft.title,
        "text": draft.body,
    }
    store.pages[number] = page
    logger.info("note created")
    return result(page)


@app.get("/notes")
def index(x_user_id: str | None = Header(default=None)):
    identity = authenticate_header(x_user_id)
    return {
        "notes": [
            result(page)
            for page in store.pages.values()
            if page["writer"] == identity
        ]
    }


@app.get("/notes/search")
def search(query: str, x_user_id: str | None = Header(default=None)):
    identity = authenticate_header(x_user_id)
    term = query.casefold()
    matches = [
        result(page)
        for page in store.pages.values()
        if page["writer"] == identity
        and (
            term in page["heading"].casefold()
            or term in page["text"].casefold()
        )
    ]
    return {"notes": matches}


@app.get("/notes/{note_id}")
def read(note_id: int, x_user_id: str | None = Header(default=None)):
    return result(find_page(note_id, authenticate_header(x_user_id)))


@app.patch("/notes/{note_id}")
def revise(
    note_id: int, draft: Draft, x_user_id: str | None = Header(default=None)
):
    page = find_page(note_id, authenticate_header(x_user_id))
    page.update(heading=draft.title, text=draft.body)
    logger.info("note updated")
    return result(page)


@app.delete("/notes/{note_id}")
def discard(note_id: int, x_user_id: str | None = Header(default=None)):
    identity = authenticate_header(x_user_id)
    find_page(note_id, identity)
    store.pages.pop(note_id)
    logger.info("note deleted")
    return {"deleted": True}

import hashlib
import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
account_numbers = itertools.count(1)
note_numbers = itertools.count(1)
account_rows = []
note_rows = []


class Signup(BaseModel):
    email: str
    password: str


class PasswordCheck(BaseModel):
    password: str


class Entry(BaseModel):
    title: str
    text: str


def password_key(value):
    return hashlib.sha256(value.encode()).hexdigest()


def find_account(identity):
    return next((row for row in account_rows if row["id"] == identity), None)


def require_account(identity):
    row = find_account(identity)
    if row is None:
        raise HTTPException(401, "Invalid credentials")
    return row


@app.post("/accounts")
def signup(body: Signup):
    identifier = str(next(account_numbers))
    account_rows.append(
        {"id": identifier, "email": body.email, "key": password_key(body.password)}
    )
    logger.info("created account")
    return {"account_id": identifier}


@app.post("/account/verify")
def check_password(
    body: PasswordCheck, identity: str | None = Header(None, alias="X-User-Id")
):
    row = find_account(identity)
    if row is None or row["key"] != password_key(body.password):
        logger.info("password check failed")
        raise HTTPException(401, "Invalid credentials")
    logger.info("password check passed")
    return {"verified": True}


@app.post("/notes")
def add_entry(body: Entry, identity: str | None = Header(None, alias="X-User-Id")):
    owner = require_account(identity)
    identifier = str(next(note_numbers))
    note_rows.append(
        {"id": identifier, "owner": owner["id"], "title": body.title, "text": body.text}
    )
    logger.info("created note")
    return {"note_id": identifier, "title": body.title}


@app.get("/notes")
def entries(identity: str | None = Header(None, alias="X-User-Id")):
    owner = require_account(identity)
    logger.info("listed notes")
    return {
        "notes": [
            {"note_id": row["id"], "title": row["title"]}
            for row in note_rows
            if row["owner"] == owner["id"]
        ]
    }


@app.get("/notes/{note_id}")
def entry(note_id: str, identity: str | None = Header(None, alias="X-User-Id")):
    owner = require_account(identity)
    row = next(
        (item for item in note_rows if item["id"] == note_id and item["owner"] == owner["id"]),
        None,
    )
    if row is None:
        raise HTTPException(404, "Not found")
    logger.info("read note")
    return {"note_id": row["id"], "title": row["title"], "text": row["text"]}

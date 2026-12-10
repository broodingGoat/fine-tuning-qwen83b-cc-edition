import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
excerpts = {}
messages = {}
next_ids = {"excerpt": 1, "message": 1}


class ExcerptInput(BaseModel):
    title: str
    text: str


class MessageInput(BaseModel):
    excerpt_id: int
    body: str


class BodyInput(BaseModel):
    body: str


class DraftInput(BaseModel):
    instruction: str


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def user_id(value):
    if not value:
        raise HTTPException(status_code=401, detail="Authentication required")
    return value


def owned(store, record_id, user):
    row = store.get(record_id)
    if row is None or row["owner"] != user:
        raise HTTPException(status_code=404, detail="Not found")
    return row


def public(row, fields):
    return {field: row[field] for field in fields}


def allocate(kind):
    result = next_ids[kind]
    next_ids[kind] += 1
    return result


@app.post("/admin/reset")
def reset():
    excerpts.clear()
    messages.clear()
    next_ids.update(excerpt=1, message=1)
    return {"ok": True}


@app.post("/excerpts")
def create_excerpt(payload: ExcerptInput, x_user_id: str | None = Header(default=None)):
    owner = user_id(x_user_id)
    record_id = allocate("excerpt")
    row = {"id": record_id, "owner": owner, **payload.model_dump()}
    excerpts[record_id] = row
    log.info("excerpt created id=%s", record_id)
    return public(row, ("id", "title", "text"))


@app.get("/excerpts/{record_id}")
def get_excerpt(record_id: int, x_user_id: str | None = Header(default=None)):
    user_id(x_user_id)
    row = excerpts.get(record_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    return public(row, ("id", "title", "text"))


@app.post("/messages")
def create_message(payload: MessageInput, x_user_id: str | None = Header(default=None)):
    owner = user_id(x_user_id)
    owned(excerpts, payload.excerpt_id, owner)
    record_id = allocate("message")
    row = {"id": record_id, "owner": owner, **payload.model_dump()}
    messages[record_id] = row
    log.info("message created id=%s", record_id)
    return public(row, ("id", "excerpt_id", "body"))


@app.get("/messages/{record_id}")
def get_message(record_id: int, x_user_id: str | None = Header(default=None)):
    return public(
        owned(messages, record_id, user_id(x_user_id)), ("id", "excerpt_id", "body")
    )


@app.patch("/messages/{record_id}")
def edit_message(
    record_id: int, payload: BodyInput, x_user_id: str | None = Header(default=None)
):
    row = owned(messages, record_id, user_id(x_user_id))
    row["body"] = payload.body
    log.info("message edited id=%s", record_id)
    return public(row, ("id", "excerpt_id", "body"))


@app.delete("/messages/{record_id}")
def delete_message(record_id: int, x_user_id: str | None = Header(default=None)):
    owned(messages, record_id, user_id(x_user_id))
    del messages[record_id]
    log.info("message deleted id=%s", record_id)
    return {"deleted": True}


@app.post("/messages/{record_id}/draft")
def draft_message(
    record_id: int, payload: DraftInput, x_user_id: str | None = Header(default=None)
):
    owner = user_id(x_user_id)
    row = owned(messages, record_id, owner)
    source = owned(excerpts, row["excerpt_id"], owner)
    log.info("draft prepared message_id=%s", record_id)
    return {"draft": "\n".join((payload.instruction, row["body"], source["text"]))}

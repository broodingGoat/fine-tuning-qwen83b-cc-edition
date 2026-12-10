import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
storage = {"excerpts": {}, "messages": {}}
sequence = [0, 0]


class NewExcerpt(BaseModel):
    title: str
    text: str


class NewMessage(BaseModel):
    excerpt_id: int
    body: str


class Revision(BaseModel):
    body: str


class DraftRequest(BaseModel):
    instruction: str


@app.exception_handler(RequestValidationError)
async def bad_input(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def member(header):
    if header is None or not header.strip():
        raise HTTPException(401, "Authentication required")
    return header


def find(table, key, header):
    caller = member(header)
    found = storage[table].get(key)
    if found is None or found["member"] != caller:
        raise HTTPException(404, "Not found")
    return found


def present(entry, table):
    if table == "excerpts":
        return {"id": entry["id"], "title": entry["title"], "text": entry["text"]}
    return {
        "id": entry["id"], "excerpt_id": entry["excerpt_id"], "body": entry["body"]
    }


@app.post("/admin/reset")
def clear_workspace():
    storage["excerpts"].clear()
    storage["messages"].clear()
    sequence[:] = [0, 0]
    return {"ok": True}


@app.post("/excerpts")
def add_excerpt(data: NewExcerpt, x_user_id: str | None = Header(None)):
    caller = member(x_user_id)
    sequence[0] += 1
    entry = dict(id=sequence[0], member=caller, title=data.title, text=data.text)
    storage["excerpts"][entry["id"]] = entry
    logger.info("created excerpt %d", entry["id"])
    return present(entry, "excerpts")


@app.get("/excerpts/{id}")
def read_excerpt(id: int, x_user_id: str | None = Header(None)):
    return present(find("excerpts", id, x_user_id), "excerpts")


@app.post("/messages")
def add_message(data: NewMessage, x_user_id: str | None = Header(None)):
    caller = member(x_user_id)
    find("excerpts", data.excerpt_id, caller)
    sequence[1] += 1
    entry = dict(
        id=sequence[1], member=caller, excerpt_id=data.excerpt_id, body=data.body
    )
    storage["messages"][entry["id"]] = entry
    logger.info("created message %d", entry["id"])
    return present(entry, "messages")


@app.get("/messages/{id}")
def read_message(id: int, x_user_id: str | None = Header(None)):
    return present(find("messages", id, x_user_id), "messages")


@app.patch("/messages/{id}")
def revise_message(id: int, data: Revision, x_user_id: str | None = Header(None)):
    entry = find("messages", id, x_user_id)
    entry["body"] = data.body
    logger.info("edited message %d", id)
    return present(entry, "messages")


@app.delete("/messages/{id}")
def remove_message(id: int, x_user_id: str | None = Header(None)):
    find("messages", id, x_user_id)
    storage["messages"].pop(id)
    logger.info("deleted message %d", id)
    return {"deleted": True}


@app.post("/messages/{id}/draft")
def make_draft(id: int, data: DraftRequest, x_user_id: str | None = Header(None)):
    entry = find("messages", id, x_user_id)
    source = find("excerpts", entry["excerpt_id"], x_user_id)
    logger.info("prepared draft for message %d", id)
    return {"draft": f"{data.instruction}\n{entry['body']}\n{source['text']}"}

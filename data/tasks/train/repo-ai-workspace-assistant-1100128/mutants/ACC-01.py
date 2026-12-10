import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
members = {}
excerpts = {}
messages = {}


class MemberInput(BaseModel):
    user_id: str
    workspace_id: str
    display_name: str
    city: str
    contact_email: str
    mobile_phone: str


class ExcerptInput(BaseModel):
    excerpt_id: str
    workspace_id: str
    title: str
    body: str


class MessageInput(BaseModel):
    message_id: str
    workspace_id: str
    excerpt_id: str
    question: str
    answer: str
    agent_note: str


class MessageEdit(BaseModel):
    question: str
    agent_note: str


def identity(value):
    if not value:
        raise HTTPException(status_code=401, detail="Identity required")
    return value


def accessible(message_id, user):
    record = messages.get(message_id)
    if record is None or (record["workspace_id"], user) not in members:
        raise HTTPException(status_code=404, detail="Message not found")
    return record


@app.post("/admin/members")
def add_member(data: MemberInput):
    members[(data.workspace_id, data.user_id)] = data.model_dump()
    log.info("member created")
    return {"user_id": data.user_id, "workspace_id": data.workspace_id}


@app.post("/admin/excerpts")
def add_excerpt(data: ExcerptInput):
    excerpts[data.excerpt_id] = data.model_dump()
    log.info("excerpt created")
    return {"excerpt_id": data.excerpt_id, "workspace_id": data.workspace_id}


@app.post("/messages")
def add_message(data: MessageInput, x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    excerpt = excerpts.get(data.excerpt_id)
    if (data.workspace_id, user) not in members or excerpt is None or excerpt["workspace_id"] != data.workspace_id:
        raise HTTPException(status_code=403, detail="Workspace relationship invalid")
    if data.message_id in messages:
        raise HTTPException(status_code=409, detail="Message already exists")
    messages[data.message_id] = {**data.model_dump(), "owner_id": user}
    log.info("message created")
    return {"message_id": data.message_id, "workspace_id": data.workspace_id}


@app.get("/messages")
def list_messages(x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    return {
        "messages": [
            {
                "message_id": message["message_id"],
                "question": message["question"],
                "excerpt_title": excerpts[message["excerpt_id"]]["title"],
            }
            for message in messages.values()
            if message["owner_id"] == user
        ]
    }


@app.get("/messages/{message_id}")
def get_message(message_id: str, x_user_id: str | None = Header(default=None)):
    message = accessible(message_id, identity(x_user_id))
    return {
        "message_id": message_id,
        "question": message["question"],
        "answer": message["answer"],
        "excerpt_id": message["excerpt_id"],
        "excerpt_title": excerpts[message["excerpt_id"]]["title"],
    }


@app.get("/messages/{message_id}/source")
def get_source(message_id: str, x_user_id: str | None = Header(default=None)):
    message = accessible(message_id, identity(x_user_id))
    excerpt = excerpts[message["excerpt_id"]]
    return {"excerpt_id": excerpt["excerpt_id"], "title": excerpt["title"], "body": excerpt["body"]}


@app.patch("/messages/{message_id}")
def edit_message(message_id: str, data: MessageEdit, x_user_id: str | None = Header(default=None)):
    message = accessible(message_id, identity(x_user_id))
    message["question"] = data.question
    message["agent_note"] = data.agent_note
    log.info("message edited")
    return {"message_id": message_id, "question": message["question"]}


@app.delete("/messages/{message_id}")
def delete_message(message_id: str, x_user_id: str | None = Header(default=None)):
    accessible(message_id, identity(x_user_id))
    del messages[message_id]
    log.info("message deleted")
    return {"deleted": True}

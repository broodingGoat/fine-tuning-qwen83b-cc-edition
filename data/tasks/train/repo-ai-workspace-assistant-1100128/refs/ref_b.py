import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")


class Member(BaseModel):
    user_id: str
    workspace_id: str
    display_name: str
    city: str
    contact_email: str
    mobile_phone: str


class Excerpt(BaseModel):
    excerpt_id: str
    workspace_id: str
    title: str
    body: str


class NewMessage(BaseModel):
    message_id: str
    workspace_id: str
    excerpt_id: str
    question: str
    answer: str
    agent_note: str


class Edit(BaseModel):
    question: str
    agent_note: str


@dataclass
class Conversation:
    input: NewMessage
    owner: str


roster: dict[str, dict[str, Member]] = {}
documents: dict[str, Excerpt] = {}
conversations: dict[str, Conversation] = {}


def caller(header: str | None):
    if header is None or header == "":
        raise HTTPException(401, "Identity required")
    return header


def conversation_for(message_id: str, header: str | None):
    user = caller(header)
    conversation = conversations.get(message_id)
    if conversation is None or conversation.owner != user:
        raise HTTPException(404, "Message not found")
    return conversation


@app.post("/admin/members")
def register_member(member: Member):
    roster.setdefault(member.workspace_id, {})[member.user_id] = member
    logger.info("member created")
    return {"user_id": member.user_id, "workspace_id": member.workspace_id}


@app.post("/admin/excerpts")
def register_excerpt(excerpt: Excerpt):
    documents[excerpt.excerpt_id] = excerpt
    logger.info("excerpt created")
    return {"excerpt_id": excerpt.excerpt_id, "workspace_id": excerpt.workspace_id}


@app.post("/messages")
def create_message(data: NewMessage, x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    doc = documents.get(data.excerpt_id)
    if user not in roster.get(data.workspace_id, {}) or doc is None or doc.workspace_id != data.workspace_id:
        raise HTTPException(403, "Workspace relationship invalid")
    if data.message_id in conversations:
        raise HTTPException(409, "Message already exists")
    conversations[data.message_id] = Conversation(input=data, owner=user)
    logger.info("message created")
    return {"message_id": data.message_id, "workspace_id": data.workspace_id}


@app.get("/messages")
def message_index(x_user_id: str | None = Header(default=None)):
    user = caller(x_user_id)
    cards = []
    for row in conversations.values():
        if row.owner == user:
            cards.append({
                "message_id": row.input.message_id,
                "question": row.input.question,
                "excerpt_title": documents[row.input.excerpt_id].title,
            })
    return {"messages": cards}


@app.get("/messages/{message_id}")
def message_detail(message_id: str, x_user_id: str | None = Header(default=None)):
    row = conversation_for(message_id, x_user_id)
    entry = row.input
    return {
        "message_id": entry.message_id,
        "question": entry.question,
        "answer": entry.answer,
        "excerpt_id": entry.excerpt_id,
        "excerpt_title": documents[entry.excerpt_id].title,
    }


@app.get("/messages/{message_id}/source")
def message_source(message_id: str, x_user_id: str | None = Header(default=None)):
    row = conversation_for(message_id, x_user_id)
    doc = documents[row.input.excerpt_id]
    return {"excerpt_id": doc.excerpt_id, "title": doc.title, "body": doc.body}


@app.patch("/messages/{message_id}")
def revise_message(message_id: str, data: Edit, x_user_id: str | None = Header(default=None)):
    row = conversation_for(message_id, x_user_id)
    row.input.question = data.question
    row.input.agent_note = data.agent_note
    logger.info("message edited")
    return {"message_id": message_id, "question": row.input.question}


@app.delete("/messages/{message_id}")
def remove_message(message_id: str, x_user_id: str | None = Header(default=None)):
    conversation_for(message_id, x_user_id)
    del conversations[message_id]
    logger.info("message deleted")
    return {"deleted": True}

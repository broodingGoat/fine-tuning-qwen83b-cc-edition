import logging
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
conversations = {}


class Message(BaseModel):
    speaker: str
    text: str


class CredentialCard(BaseModel):
    service_name: str
    login_email: str
    access_key: str
    recovery_phone: str


class NewConversation(BaseModel):
    title: str
    messages: list[Message]
    credential_card: CredentialCard | None = None


class NewSummary(BaseModel):
    summary_text: str


def identity(x_user_id: str | None) -> str:
    if not x_user_id:
        raise HTTPException(status_code=401, detail="User required")
    return x_user_id


def owned(conversation_id: str, user: str) -> dict:
    item = conversations.get(conversation_id)
    if item is None or item["owner"] != user:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return item


@app.post("/conversations")
def create_conversation(
    body: NewConversation, x_user_id: str | None = Header(default=None)
):
    user = identity(x_user_id)
    cid = str(uuid4())
    conversations[cid] = {
        "owner": user,
        "title": body.title,
        "messages": [m.model_dump() for m in body.messages],
        "credential_card": (
            body.credential_card.model_dump() if body.credential_card else None
        ),
        "summary_text": None,
    }
    integrations.track(
        "conversation_created",
        {
            "conversation_id": cid,
            "message_count": len(body.messages),
            "credential_card": conversations[cid]["credential_card"],
        },
    )
    logger.info("conversation_created id=%s", cid)
    return {
        "conversation_id": cid,
        "title": body.title,
        "message_count": len(body.messages),
    }


@app.get("/conversations")
def list_conversations(x_user_id: str | None = Header(default=None)):
    user = identity(x_user_id)
    return {
        "conversations": [
            {
                "conversation_id": cid,
                "title": item["title"],
                "message_count": len(item["messages"]),
            }
            for cid, item in conversations.items()
            if item["owner"] == user
        ]
    }


@app.get("/conversations/{conversation_id}")
def read_conversation(
    conversation_id: str, x_user_id: str | None = Header(default=None)
):
    item = owned(conversation_id, identity(x_user_id))
    return {
        "conversation_id": conversation_id,
        "title": item["title"],
        "messages": item["messages"],
        "credential_card": item["credential_card"],
        "summary_text": item["summary_text"],
    }


@app.post("/conversations/{conversation_id}/summary")
def save_summary(
    conversation_id: str,
    body: NewSummary,
    x_user_id: str | None = Header(default=None),
):
    item = owned(conversation_id, identity(x_user_id))
    item["summary_text"] = body.summary_text
    integrations.track("summary_saved", {"conversation_id": conversation_id})
    logger.info("summary_saved id=%s", conversation_id)
    return {"conversation_id": conversation_id, "summary_text": item["summary_text"]}


@app.get("/conversations/{conversation_id}/summary")
def read_summary(
    conversation_id: str, x_user_id: str | None = Header(default=None)
):
    item = owned(conversation_id, identity(x_user_id))
    return {"conversation_id": conversation_id, "summary_text": item["summary_text"]}

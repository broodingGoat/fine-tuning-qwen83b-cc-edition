import itertools
import logging
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
logger = logging.getLogger("app")
next_id = itertools.count(1)
conversations = {}


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class NewConversation(BaseModel):
    title: str
    messages: list[Message]


def owned(conversation_id, owner):
    row = conversations.get(conversation_id)
    if row is None or row["owner"] != owner or row.get("deleted", False):
        raise HTTPException(status_code=404, detail="Conversation not found")
    return row


def detail(conversation_id, row):
    return {
        "id": conversation_id,
        "title": row["title"],
        "messages": [dict(message) for message in row["messages"]],
    }


@app.post("/conversations")
def create(payload: NewConversation, x_user_id: str = Header()):
    conversation_id = next(next_id)
    messages = [message.model_dump() for message in payload.messages]
    conversations[conversation_id] = {
        "owner": x_user_id,
        "title": payload.title,
        "messages": messages,
    }
    logger.info("conversation.created id=%s", conversation_id)
    return {
        "id": conversation_id,
        "title": payload.title,
        "message_count": len(messages),
    }


@app.get("/conversations")
def list_conversations(x_user_id: str = Header()):
    return {
        "conversations": [
            {"id": key, "title": row["title"], "message_count": len(row["messages"])}
            for key, row in conversations.items()
            if row["owner"] == x_user_id and not row.get("deleted", False)
        ]
    }


@app.get("/history/search")
def search(q: str, x_user_id: str = Header()):
    needle = q.casefold()
    return {
        "conversations": [
            {"id": key, "title": row["title"]}
            for key, row in conversations.items()
            if row["owner"] == x_user_id
            and not row.get("deleted", False)
            and (
                needle in row["title"].casefold()
                or any(needle in m["content"].casefold() for m in row["messages"])
            )
        ]
    }


@app.get("/history/export")
def export(x_user_id: str = Header()):
    return {
        "conversations": [
            detail(key, row)
            for key, row in conversations.items()
            if row["owner"] == x_user_id
        ]
    }


@app.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, x_user_id: str = Header()):
    return detail(conversation_id, owned(conversation_id, x_user_id))


@app.post("/conversations/{conversation_id}/messages")
def append_message(
    conversation_id: int, payload: Message, x_user_id: str = Header()
):
    row = owned(conversation_id, x_user_id)
    row["messages"].append(payload.model_dump())
    logger.info("conversation.message_added id=%s", conversation_id)
    return {"id": conversation_id, "message_count": len(row["messages"])}


@app.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, x_user_id: str = Header()):
    row = owned(conversation_id, x_user_id)
    row["deleted"] = True
    logger.info("conversation.deleted id=%s", conversation_id)
    return {"deleted": True}

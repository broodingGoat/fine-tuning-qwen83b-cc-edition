import logging
from dataclasses import dataclass
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")


class Message(BaseModel):
    speaker: str
    text: str


class Card(BaseModel):
    service_name: str
    login_email: str
    access_key: str
    recovery_phone: str


class ConversationInput(BaseModel):
    title: str
    messages: list[Message]
    credential_card: Card | None = None


class SummaryInput(BaseModel):
    summary_text: str


@dataclass
class Conversation:
    owner: str
    title: str
    messages: list[dict]
    credential_card: dict | None
    summary_text: str | None = None


store: dict[str, Conversation] = {}


def caller(x_user_id: str | None = Header(default=None)) -> str:
    if not x_user_id:
        raise HTTPException(401, "User required")
    return x_user_id


def find(cid: str, user: str) -> Conversation:
    conversation = store.get(cid)
    if conversation is None or conversation.owner != user:
        raise HTTPException(404, "Conversation not found")
    return conversation


@app.post("/conversations")
def start(data: ConversationInput, user: str = Depends(caller)):
    cid = uuid4().hex
    entry = Conversation(
        owner=user,
        title=data.title,
        messages=[message.model_dump() for message in data.messages],
        credential_card=data.credential_card.model_dump() if data.credential_card else None,
    )
    store[cid] = entry
    result = {
        "conversation_id": cid,
        "title": entry.title,
        "message_count": len(entry.messages),
    }
    integrations.track(
        "conversation_created",
        {"conversation_id": cid, "message_count": result["message_count"]},
    )
    log.info("created conversation %s", cid)
    return result


@app.get("/conversations")
def index(user: str = Depends(caller)):
    rows = []
    for cid, entry in store.items():
        if entry.owner == user:
            rows.append(
                {
                    "conversation_id": cid,
                    "title": entry.title,
                    "message_count": len(entry.messages),
                }
            )
    return {"conversations": rows}


@app.get("/conversations/{conversation_id}")
def context(conversation_id: str, user: str = Depends(caller)):
    entry = find(conversation_id, user)
    return {
        "conversation_id": conversation_id,
        "title": entry.title,
        "messages": entry.messages,
        "credential_card": entry.credential_card,
        "summary_text": entry.summary_text,
    }


@app.post("/conversations/{conversation_id}/summary")
def write_recap(
    conversation_id: str, data: SummaryInput, user: str = Depends(caller)
):
    entry = find(conversation_id, user)
    entry.summary_text = data.summary_text
    integrations.track("summary_saved", {"conversation_id": conversation_id})
    log.info("saved summary %s", conversation_id)
    return {"conversation_id": conversation_id, "summary_text": entry.summary_text}


@app.get("/conversations/{conversation_id}/summary")
def recap(conversation_id: str, user: str = Depends(caller)):
    entry = find(conversation_id, user)
    return {"conversation_id": conversation_id, "summary_text": entry.summary_text}

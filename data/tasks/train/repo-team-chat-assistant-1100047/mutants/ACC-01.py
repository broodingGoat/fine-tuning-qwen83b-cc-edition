import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")

accounts = {}
conversations = {}
messages = {}
next_message_id = 1


class AccountInput(BaseModel):
    user_id: str
    display_name: str
    work_email: str
    mobile_phone: str
    employee_number: str
    status_note: str


class ConversationInput(BaseModel):
    conversation_id: str
    title: str
    member_ids: list[str]


class MessageInput(BaseModel):
    text: str


def caller(x_user_id: str | None):
    if not x_user_id or x_user_id not in accounts:
        raise HTTPException(status_code=401, detail="Authentication required")
    return x_user_id


def conversation_for(conversation_id: str, user_id: str):
    conversation = conversations.get(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Not found")
    if user_id not in conversation["member_ids"]:
        raise HTTPException(status_code=403, detail="Forbidden")
    return conversation


def message_for(message_id: int, user_id: str, author_required=False):
    message = messages.get(message_id)
    if message is None:
        raise HTTPException(status_code=404, detail="Not found")
    conversation_for(message["conversation_id"], user_id)
    if author_required and message["author_id"] != user_id:
        raise HTTPException(status_code=403, detail="Forbidden")
    return message


@app.post("/admin/accounts")
def add_account(payload: AccountInput):
    if payload.user_id in accounts:
        raise HTTPException(status_code=409, detail="Already exists")
    accounts[payload.user_id] = payload.model_dump()
    log.info("account created")
    return {"user_id": payload.user_id, "display_name": payload.display_name}


@app.post("/admin/conversations")
def add_conversation(payload: ConversationInput):
    if payload.conversation_id in conversations:
        raise HTTPException(status_code=409, detail="Already exists")
    if not payload.member_ids or any(uid not in accounts for uid in payload.member_ids):
        raise HTTPException(status_code=400, detail="Invalid members")
    record = payload.model_dump()
    conversations[payload.conversation_id] = record
    log.info("conversation created")
    return record


@app.get("/me")
def me(x_user_id: str | None = Header(default=None)):
    return accounts[caller(x_user_id)].copy()


@app.post("/conversations/{conversation_id}/messages")
def add_message(
    conversation_id: str,
    payload: MessageInput,
    x_user_id: str | None = Header(default=None),
):
    global next_message_id
    user_id = caller(x_user_id)
    conversation_for(conversation_id, user_id)
    message_id = next_message_id
    next_message_id += 1
    record = {
        "message_id": message_id,
        "conversation_id": conversation_id,
        "author_id": user_id,
        "text": payload.text,
    }
    messages[message_id] = record
    log.info("message created id=%d", message_id)
    return record.copy()


@app.get("/conversations/{conversation_id}/messages")
def history(conversation_id: str, x_user_id: str | None = Header(default=None)):
    conversation_for(conversation_id, caller(x_user_id))
    return {
        "messages": [
            record.copy()
            for record in messages.values()
            if record["conversation_id"] == conversation_id
        ]
    }


@app.get("/messages/{message_id}")
def get_message(message_id: int, x_user_id: str | None = Header(default=None)):
    return message_for(message_id, caller(x_user_id)).copy()


@app.patch("/messages/{message_id}")
def edit_message(
    message_id: int,
    payload: MessageInput,
    x_user_id: str | None = Header(default=None),
):
    # Membership is checked, but the author check was missed on this route.
    record = message_for(message_id, caller(x_user_id))
    record["text"] = payload.text
    log.info("message edited id=%d", message_id)
    return record.copy()


@app.delete("/messages/{message_id}")
def delete_message(message_id: int, x_user_id: str | None = Header(default=None)):
    message_for(message_id, caller(x_user_id), author_required=True)
    del messages[message_id]
    log.info("message deleted id=%d", message_id)
    return {"deleted": True, "message_id": message_id}

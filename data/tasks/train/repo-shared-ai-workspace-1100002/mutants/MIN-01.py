import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
numbers = itertools.count(1)
profiles = {}
conversations = {}
messages = {}
documents = {}


class ProfileInput(BaseModel):
    display_name: str
    city: str
    contact_email: str
    recovery_phone: str
    birth_date: str


class TitleInput(BaseModel):
    title: str


class MessageInput(BaseModel):
    text: str


class DocumentInput(BaseModel):
    filename: str
    content: str


def new_id():
    return str(next(numbers))


def conversation_for(cid, user):
    row = conversations.get(cid)
    if row is None or row["owner"] != user:
        raise HTTPException(404, "Not found")
    return row


def message_for(cid, mid, user):
    conversation_for(cid, user)
    row = messages.get(mid)
    if row is None or row["conversation_id"] != cid:
        raise HTTPException(404, "Not found")
    return row


def document_for(cid, did, user):
    conversation_for(cid, user)
    row = documents.get(did)
    if row is None or row["conversation_id"] != cid:
        raise HTTPException(404, "Not found")
    return row


def profile_view(profile):
    return {"display_name": profile["display_name"], "city": profile["city"]}


def message_view(row):
    return {
        "id": row["id"],
        "text": row["text"],
        "author_display_name": row["author_display_name"],
    }


@app.post("/users/me")
def save_profile(body: ProfileInput, user: str = Header(..., alias="X-User-Id")):
    profiles[user] = body.model_dump()
    log.info("profile_saved")
    return profile_view(profiles[user])


@app.get("/users/me")
def get_profile(user: str = Header(..., alias="X-User-Id")):
    if user not in profiles:
        raise HTTPException(404, "Not found")
    return profile_view(profiles[user])


@app.post("/conversations")
def make_conversation(body: TitleInput, user: str = Header(..., alias="X-User-Id")):
    cid = new_id()
    conversations[cid] = {"id": cid, "title": body.title, "owner": user}
    log.info("conversation_created id=%s", cid)
    return {"id": cid, "title": body.title}


@app.get("/conversations")
def list_conversations(user: str = Header(..., alias="X-User-Id")):
    result = []
    for row in conversations.values():
        if row["owner"] == user:
            cid = row["id"]
            result.append({
                "id": cid,
                "title": row["title"],
                "message_count": sum(m["conversation_id"] == cid for m in messages.values()),
                "document_count": sum(d["conversation_id"] == cid for d in documents.values()),
                # Reusing the full stored records for sidebar previews also
                # includes material meant for the reading and document views.
                "message_previews": [
                    m["text"] for m in messages.values() if m["conversation_id"] == cid
                ],
                "document_previews": [
                    d["content"] for d in documents.values() if d["conversation_id"] == cid
                ],
            })
    return {"conversations": result}


@app.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: str, user: str = Header(..., alias="X-User-Id")):
    row = conversation_for(conversation_id, user)
    return {
        "id": row["id"],
        "title": row["title"],
        "messages": [
            message_view(m) for m in messages.values()
            if m["conversation_id"] == conversation_id
        ],
        "documents": [
            {"id": d["id"], "filename": d["filename"]}
            for d in documents.values() if d["conversation_id"] == conversation_id
        ],
    }


@app.post("/conversations/{conversation_id}/messages")
def add_message(
    conversation_id: str, body: MessageInput,
    user: str = Header(..., alias="X-User-Id"),
):
    conversation_for(conversation_id, user)
    mid = new_id()
    row = {
        "id": mid, "conversation_id": conversation_id, "text": body.text,
        "author_display_name": profiles.get(user, {}).get("display_name", user),
    }
    messages[mid] = row
    log.info("message_created id=%s", mid)
    return message_view(row)


@app.get("/conversations/{conversation_id}/messages/{message_id}")
def get_message(
    conversation_id: str, message_id: str,
    user: str = Header(..., alias="X-User-Id"),
):
    return message_view(message_for(conversation_id, message_id, user))


@app.patch("/conversations/{conversation_id}/messages/{message_id}")
def edit_message(
    conversation_id: str, message_id: str, body: MessageInput,
    user: str = Header(..., alias="X-User-Id"),
):
    row = message_for(conversation_id, message_id, user)
    row["text"] = body.text
    log.info("message_edited id=%s", message_id)
    return message_view(row)


@app.post("/conversations/{conversation_id}/documents")
def add_document(
    conversation_id: str, body: DocumentInput,
    user: str = Header(..., alias="X-User-Id"),
):
    conversation_for(conversation_id, user)
    did = new_id()
    documents[did] = {
        "id": did, "conversation_id": conversation_id,
        "filename": body.filename, "content": body.content,
    }
    log.info("document_uploaded id=%s", did)
    return {"id": did, "filename": body.filename}


@app.get("/conversations/{conversation_id}/documents/{document_id}")
def get_document(
    conversation_id: str, document_id: str,
    user: str = Header(..., alias="X-User-Id"),
):
    row = document_for(conversation_id, document_id, user)
    return {"id": row["id"], "filename": row["filename"], "content": row["content"]}

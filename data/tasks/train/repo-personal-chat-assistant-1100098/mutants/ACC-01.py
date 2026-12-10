import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
app.state.conversations = {}
app.state.deliveries = {}
logger = logging.getLogger("app")


class NewConversation(BaseModel):
    title: str
    recap_email: str


class NewMessage(BaseModel):
    text: str


class NewDocument(BaseModel):
    filename: str
    contents: str


def next_id(records):
    return max(records, default=0) + 1


def owned(conversation_id, user_id):
    record = app.state.conversations.get(conversation_id)
    if record is None or record["owner_id"] != user_id:
        raise HTTPException(status_code=404, detail="Not found")
    return record


def detail(record):
    return {
        key: record[key]
        for key in (
            "conversation_id",
            "title",
            "recap_email",
            "messages",
            "documents",
        )
    }


@app.post("/conversations")
def create_conversation(
    data: NewConversation, user_id: str = Header(..., alias="X-User-Id")
):
    cid = next_id(app.state.conversations)
    app.state.conversations[cid] = {
        "conversation_id": cid,
        "owner_id": user_id,
        "title": data.title,
        "recap_email": data.recap_email,
        "messages": [],
        "documents": [],
    }
    logger.info("conversation created id=%s", cid)
    return {"conversation_id": cid, "title": data.title}


@app.get("/conversations/{conversation_id}")
def read_conversation(
    conversation_id: int, user_id: str = Header(..., alias="X-User-Id")
):
    # The detail handler looks up by ID without checking its owner.
    record = app.state.conversations.get(conversation_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Not found")
    return detail(record)


@app.post("/conversations/{conversation_id}/messages")
def add_message(
    conversation_id: int,
    data: NewMessage,
    user_id: str = Header(..., alias="X-User-Id"),
):
    record = owned(conversation_id, user_id)
    message = {
        "message_id": len(record["messages"]) + 1,
        "speaker": "user",
        "text": data.text,
    }
    record["messages"].append(message)
    logger.info("message added conversation=%s", conversation_id)
    return message


@app.post("/conversations/{conversation_id}/documents")
def add_document(
    conversation_id: int,
    data: NewDocument,
    user_id: str = Header(..., alias="X-User-Id"),
):
    record = owned(conversation_id, user_id)
    document = {
        "document_id": len(record["documents"]) + 1,
        "filename": data.filename,
        "contents": data.contents,
    }
    record["documents"].append(document)
    logger.info("document added conversation=%s", conversation_id)
    return {"document_id": document["document_id"], "filename": data.filename}


@app.post("/conversations/{conversation_id}/email-recap")
def email_recap(
    conversation_id: int, user_id: str = Header(..., alias="X-User-Id")
):
    record = owned(conversation_id, user_id)
    subject = f"Recap: {record['title']}"
    body = "\n".join(message["text"] for message in record["messages"])
    integrations.send_email(record["recap_email"], subject, body)
    delivery_id = next_id(app.state.deliveries)
    app.state.deliveries[delivery_id] = {
        "delivery_id": delivery_id,
        "conversation_id": conversation_id,
        "owner_id": user_id,
        "service": "email",
        "recipient": record["recap_email"],
        "subject": subject,
        "body": body,
    }
    logger.info("recap delivered id=%s", delivery_id)
    return {"delivery_id": delivery_id, "sent": True}


@app.get("/me/data")
def my_data(user_id: str = Header(..., alias="X-User-Id")):
    conversations = [
        {"owner_id": user_id, **detail(record)}
        for record in app.state.conversations.values()
        if record["owner_id"] == user_id
    ]
    deliveries = [
        delivery.copy()
        for delivery in app.state.deliveries.values()
        if delivery["owner_id"] == user_id
    ]
    outside_services = [
        {
            "service": delivery["service"],
            "delivery_id": delivery["delivery_id"],
            "recipient": delivery["recipient"],
        }
        for delivery in deliveries
    ]
    return {
        "conversations": conversations,
        "deliveries": deliveries,
        "outside_services": outside_services,
    }

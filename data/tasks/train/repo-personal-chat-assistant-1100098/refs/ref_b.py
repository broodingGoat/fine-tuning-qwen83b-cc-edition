import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
app.state.conversations = {}
app.state.deliveries = {}
events = logging.getLogger("app")


class ConversationInput(BaseModel):
    title: str
    recap_email: str


class MessageInput(BaseModel):
    text: str


class DocumentInput(BaseModel):
    filename: str
    contents: str


def find_for_user(number, user):
    conversation = app.state.conversations.get(number)
    if not conversation or conversation["owner_id"] != user:
        raise HTTPException(404, "Not found")
    return conversation


def public_conversation(conversation):
    return {
        "conversation_id": conversation["conversation_id"],
        "title": conversation["title"],
        "recap_email": conversation["recap_email"],
        "messages": list(conversation["messages"]),
        "documents": list(conversation["documents"]),
    }


@app.post("/conversations")
def start(
    payload: ConversationInput, user: str = Header(..., alias="X-User-Id")
):
    number = 1 + max(app.state.conversations.keys(), default=0)
    conversation = {
        "conversation_id": number,
        "owner_id": user,
        "title": payload.title,
        "recap_email": payload.recap_email,
        "messages": [],
        "documents": [],
    }
    app.state.conversations[number] = conversation
    events.info("started conversation %d", number)
    return {"conversation_id": number, "title": conversation["title"]}


@app.get("/conversations/{conversation_id}")
def show(conversation_id: int, user: str = Header(..., alias="X-User-Id")):
    return public_conversation(find_for_user(conversation_id, user))


@app.post("/conversations/{conversation_id}/messages")
def write(
    conversation_id: int,
    payload: MessageInput,
    user: str = Header(..., alias="X-User-Id"),
):
    conversation = find_for_user(conversation_id, user)
    message = dict(
        message_id=len(conversation["messages"]) + 1,
        speaker="user",
        text=payload.text,
    )
    conversation["messages"].append(message)
    events.info("wrote message in conversation %d", conversation_id)
    return message


@app.post("/conversations/{conversation_id}/documents")
def upload(
    conversation_id: int,
    payload: DocumentInput,
    user: str = Header(..., alias="X-User-Id"),
):
    conversation = find_for_user(conversation_id, user)
    number = len(conversation["documents"]) + 1
    conversation["documents"].append(
        dict(document_id=number, filename=payload.filename, contents=payload.contents)
    )
    events.info("uploaded document to conversation %d", conversation_id)
    return {"document_id": number, "filename": payload.filename}


@app.post("/conversations/{conversation_id}/email-recap")
def deliver(conversation_id: int, user: str = Header(..., alias="X-User-Id")):
    conversation = find_for_user(conversation_id, user)
    address = conversation["recap_email"]
    subject = "Recap: " + conversation["title"]
    body = "\n".join(item["text"] for item in conversation["messages"])
    integrations.send_email(address, subject, body)

    number = 1 + max(app.state.deliveries.keys(), default=0)
    app.state.deliveries[number] = dict(
        delivery_id=number,
        conversation_id=conversation_id,
        owner_id=user,
        service="email",
        recipient=address,
        subject=subject,
        body=body,
    )
    events.info("sent recap delivery %d", number)
    return {"delivery_id": number, "sent": True}


@app.get("/me/data")
def inventory(user: str = Header(..., alias="X-User-Id")):
    my_conversations = []
    for conversation in app.state.conversations.values():
        if conversation["owner_id"] == user:
            my_conversations.append(
                {"owner_id": conversation["owner_id"], **public_conversation(conversation)}
            )

    my_deliveries = []
    destinations = []
    for delivery in app.state.deliveries.values():
        if delivery["owner_id"] != user:
            continue
        my_deliveries.append(dict(delivery))
        destinations.append(
            {
                "service": delivery["service"],
                "delivery_id": delivery["delivery_id"],
                "recipient": delivery["recipient"],
            }
        )
    return {
        "conversations": my_conversations,
        "deliveries": my_deliveries,
        "outside_services": destinations,
    }

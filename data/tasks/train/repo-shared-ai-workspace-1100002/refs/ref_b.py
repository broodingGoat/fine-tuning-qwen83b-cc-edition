import logging
from dataclasses import dataclass, field
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")


class ProfileForm(BaseModel):
    display_name: str
    city: str
    contact_email: str
    recovery_phone: str
    birth_date: str


class NewConversation(BaseModel):
    title: str


class MessageForm(BaseModel):
    text: str


class UploadForm(BaseModel):
    filename: str
    content: str


@dataclass
class Thread:
    title: str
    owner: str
    messages: dict = field(default_factory=dict)
    documents: dict = field(default_factory=dict)


class Memory:
    def __init__(self):
        self.people = {}
        self.threads = {}

    def thread(self, thread_id, user):
        thread = self.threads.get(thread_id)
        if not thread or thread.owner != user:
            raise HTTPException(status_code=404, detail="Not found")
        return thread

    def message(self, thread_id, message_id, user):
        thread = self.thread(thread_id, user)
        if message_id not in thread.messages:
            raise HTTPException(status_code=404, detail="Not found")
        return thread.messages[message_id]

    def document(self, thread_id, document_id, user):
        thread = self.thread(thread_id, user)
        if document_id not in thread.documents:
            raise HTTPException(status_code=404, detail="Not found")
        return thread.documents[document_id]


store = Memory()


def identity(x_user_id: str = Header(..., alias="X-User-Id")):
    return x_user_id


def profile_card(person):
    return {key: person[key] for key in ("display_name", "city")}


def message_card(msg_id, msg):
    return {
        "id": msg_id,
        "text": msg["text"],
        "author_display_name": msg["author_display_name"],
    }


@app.post("/users/me")
def put_person(body: ProfileForm, x_user_id: str = Header(..., alias="X-User-Id")):
    store.people[x_user_id] = body.model_dump()
    logger.info("profile_saved")
    return profile_card(store.people[x_user_id])


@app.get("/users/me")
def read_person(x_user_id: str = Header(..., alias="X-User-Id")):
    person = store.people.get(x_user_id)
    if person is None:
        raise HTTPException(status_code=404, detail="Not found")
    return profile_card(person)


@app.post("/conversations")
def start_thread(body: NewConversation, x_user_id: str = Header(..., alias="X-User-Id")):
    thread_id = uuid4().hex
    store.threads[thread_id] = Thread(title=body.title, owner=x_user_id)
    logger.info("conversation_created id=%s", thread_id)
    return {"id": thread_id, "title": body.title}


@app.get("/conversations")
def sidebar(x_user_id: str = Header(..., alias="X-User-Id")):
    return {
        "conversations": [
            {
                "id": thread_id,
                "title": thread.title,
                "message_count": len(thread.messages),
                "document_count": len(thread.documents),
            }
            for thread_id, thread in store.threads.items()
            if thread.owner == x_user_id
        ]
    }


@app.get("/conversations/{conversation_id}")
def read_thread(
    conversation_id: str, x_user_id: str = Header(..., alias="X-User-Id")
):
    thread = store.thread(conversation_id, x_user_id)
    return {
        "id": conversation_id,
        "title": thread.title,
        "messages": [
            message_card(mid, message) for mid, message in thread.messages.items()
        ],
        "documents": [
            {"id": did, "filename": doc["filename"]}
            for did, doc in thread.documents.items()
        ],
    }


@app.post("/conversations/{conversation_id}/messages")
def write_message(
    conversation_id: str, body: MessageForm,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    thread = store.thread(conversation_id, x_user_id)
    mid = uuid4().hex
    thread.messages[mid] = {
        "text": body.text,
        "author_display_name": store.people.get(x_user_id, {}).get(
            "display_name", x_user_id
        ),
    }
    logger.info("message_created id=%s", mid)
    return message_card(mid, thread.messages[mid])


@app.get("/conversations/{conversation_id}/messages/{message_id}")
def read_message(
    conversation_id: str, message_id: str,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    return message_card(
        message_id, store.message(conversation_id, message_id, x_user_id)
    )


@app.patch("/conversations/{conversation_id}/messages/{message_id}")
def revise_message(
    conversation_id: str, message_id: str, body: MessageForm,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    message = store.message(conversation_id, message_id, x_user_id)
    message["text"] = body.text
    logger.info("message_edited id=%s", message_id)
    return message_card(message_id, message)


@app.post("/conversations/{conversation_id}/documents")
def upload_document(
    conversation_id: str, body: UploadForm,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    thread = store.thread(conversation_id, x_user_id)
    did = uuid4().hex
    thread.documents[did] = {"filename": body.filename, "content": body.content}
    logger.info("document_uploaded id=%s", did)
    return {"id": did, "filename": body.filename}


@app.get("/conversations/{conversation_id}/documents/{document_id}")
def open_document(
    conversation_id: str, document_id: str,
    x_user_id: str = Header(..., alias="X-User-Id"),
):
    doc = store.document(conversation_id, document_id, x_user_id)
    return {"id": document_id, "filename": doc["filename"], "content": doc["content"]}

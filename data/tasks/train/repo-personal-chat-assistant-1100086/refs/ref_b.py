import logging
from typing import Literal

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


app = FastAPI()
log = logging.getLogger("app")


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    title: str
    messages: list[ChatMessage]


class History:
    def __init__(self):
        self.entries = {}
        self.sequence = 0

    def add(self, person, request):
        self.sequence += 1
        number = self.sequence
        self.entries[number] = {
            "person": person,
            "title": request.title,
            "messages": [m.model_dump() for m in request.messages],
        }
        return number

    def for_person(self, person):
        return [
            (number, entry)
            for number, entry in self.entries.items()
            if entry["person"] == person
        ]

    def find(self, number, person):
        entry = self.entries.get(number)
        if entry is None or entry["person"] != person:
            raise HTTPException(404, "Conversation not found")
        return entry


history = History()


def full(number, entry):
    return {
        "id": number,
        "title": entry["title"],
        "messages": [message.copy() for message in entry["messages"]],
    }


@app.post("/conversations")
def start(body: ChatRequest, x_user_id: str = Header()):
    number = history.add(x_user_id, body)
    log.info("conversation.created id=%d", number)
    return {
        "id": number,
        "title": body.title,
        "message_count": len(body.messages),
    }


@app.get("/conversations")
def index(x_user_id: str = Header()):
    summaries = []
    for number, entry in history.for_person(x_user_id):
        summaries.append(
            {
                "id": number,
                "title": entry["title"],
                "message_count": len(entry["messages"]),
            }
        )
    return {"conversations": summaries}


@app.get("/history/search")
def find_text(q: str, x_user_id: str = Header()):
    results = []
    for number, entry in history.for_person(x_user_id):
        text = [entry["title"]] + [m["content"] for m in entry["messages"]]
        if any(q.casefold() in part.casefold() for part in text):
            results.append({"id": number, "title": entry["title"]})
    return {"conversations": results}


@app.get("/history/export")
def download(x_user_id: str = Header()):
    return {
        "conversations": [
            full(number, entry) for number, entry in history.for_person(x_user_id)
        ]
    }


@app.get("/conversations/{conversation_id}")
def show(conversation_id: int, x_user_id: str = Header()):
    return full(conversation_id, history.find(conversation_id, x_user_id))


@app.post("/conversations/{conversation_id}/messages")
def reply(
    conversation_id: int, body: ChatMessage, x_user_id: str = Header()
):
    entry = history.find(conversation_id, x_user_id)
    entry["messages"].append(body.model_dump())
    log.info("conversation.message_added id=%d", conversation_id)
    return {"id": conversation_id, "message_count": len(entry["messages"])}


@app.delete("/conversations/{conversation_id}")
def remove(conversation_id: int, x_user_id: str = Header()):
    history.find(conversation_id, x_user_id)
    history.entries.pop(conversation_id)
    log.info("conversation.deleted id=%d", conversation_id)
    return {"deleted": True}

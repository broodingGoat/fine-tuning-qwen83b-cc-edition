import itertools
import logging
from dataclasses import dataclass

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")


class Account(BaseModel):
    user_id: str
    display_name: str
    work_email: str
    mobile_phone: str
    employee_number: str
    status_note: str


class Conversation(BaseModel):
    conversation_id: str
    title: str
    member_ids: list[str]


class TextChange(BaseModel):
    text: str


@dataclass
class ChatMessage:
    message_id: int
    conversation_id: str
    author_id: str
    text: str

    def response(self):
        return {
            "message_id": self.message_id,
            "conversation_id": self.conversation_id,
            "author_id": self.author_id,
            "text": self.text,
        }


class Store:
    def __init__(self):
        self.people: dict[str, Account] = {}
        self.rooms: dict[str, Conversation] = {}
        self.posts: dict[int, ChatMessage] = {}
        self.ids = itertools.count(1)

    def signed_in(self, supplied_id):
        person = self.people.get(supplied_id) if supplied_id else None
        if person is None:
            raise HTTPException(401, "Authentication required")
        return person

    def room_for(self, room_id, person):
        room = self.rooms.get(room_id)
        if room is None:
            raise HTTPException(404, "Not found")
        if person.user_id not in room.member_ids:
            raise HTTPException(403, "Forbidden")
        return room

    def post_for(self, post_id, person, require_author=False):
        post = self.posts.get(post_id)
        if post is None:
            raise HTTPException(404, "Not found")
        self.room_for(post.conversation_id, person)
        if require_author and post.author_id != person.user_id:
            raise HTTPException(403, "Forbidden")
        return post


store = Store()


@app.post("/admin/accounts")
def create_account(body: Account):
    if body.user_id in store.people:
        raise HTTPException(409, "Already exists")
    store.people[body.user_id] = body
    logger.info("account created")
    return {"user_id": body.user_id, "display_name": body.display_name}


@app.post("/admin/conversations")
def create_conversation(body: Conversation):
    if body.conversation_id in store.rooms:
        raise HTTPException(409, "Already exists")
    if not body.member_ids or not set(body.member_ids).issubset(store.people):
        raise HTTPException(400, "Invalid members")
    store.rooms[body.conversation_id] = body
    logger.info("conversation created")
    return body.model_dump()


@app.get("/me")
def current_account(x_user_id: str | None = Header(None)):
    return store.signed_in(x_user_id).model_dump()


@app.post("/conversations/{conversation_id}/messages")
def send_message(
    conversation_id: str, body: TextChange, x_user_id: str | None = Header(None)
):
    person = store.signed_in(x_user_id)
    store.room_for(conversation_id, person)
    post = ChatMessage(next(store.ids), conversation_id, person.user_id, body.text)
    store.posts[post.message_id] = post
    logger.info("message created id=%d", post.message_id)
    return post.response()


@app.get("/conversations/{conversation_id}/messages")
def list_messages(conversation_id: str, x_user_id: str | None = Header(None)):
    person = store.signed_in(x_user_id)
    store.room_for(conversation_id, person)
    return {
        "messages": [
            post.response()
            for post in store.posts.values()
            if post.conversation_id == conversation_id
        ]
    }


@app.get("/messages/{message_id}")
def read_message(message_id: int, x_user_id: str | None = Header(None)):
    person = store.signed_in(x_user_id)
    return store.post_for(message_id, person).response()


@app.patch("/messages/{message_id}")
def revise_message(
    message_id: int, body: TextChange, x_user_id: str | None = Header(None)
):
    person = store.signed_in(x_user_id)
    post = store.post_for(message_id, person, require_author=True)
    post.text = body.text
    logger.info("message edited id=%d", message_id)
    return post.response()


@app.delete("/messages/{message_id}")
def remove_message(message_id: int, x_user_id: str | None = Header(None)):
    person = store.signed_in(x_user_id)
    store.post_for(message_id, person, require_author=True)
    store.posts.pop(message_id)
    logger.info("message deleted id=%d", message_id)
    return {"deleted": True, "message_id": message_id}

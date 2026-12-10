import logging
from uuid import uuid4

from fastapi import Depends, FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
events = logging.getLogger("app")


class Registration(BaseModel):
    display_name: str
    email: str
    phone: str
    password: str
    city: str


class ContactChange(BaseModel):
    email: str
    phone: str


class PasswordChange(BaseModel):
    password: str


class NewMessage(BaseModel):
    subject: str
    text: str


class Memory:
    def __init__(self):
        self.users = {}
        self.inboxes = {}


db = Memory()


def caller(x_user_id: str = Header(...)):
    return x_user_id


def existing_user(user_id):
    if user_id not in db.users:
        raise HTTPException(404, "Account not found")
    return db.users[user_id]


@app.post("/accounts")
def register(body: Registration, user_id: str = Depends(caller)):
    if user_id in db.users:
        raise HTTPException(409, "Account already exists")
    db.users[user_id] = body.model_dump()
    db.inboxes[user_id] = {}
    events.info("registered account %s", user_id)
    return {"account_id": user_id, "display_name": body.display_name}


@app.get("/account/home")
def home(user_id: str = Depends(caller)):
    person = existing_user(user_id)
    events.debug("opened account home %s", user_id)
    return dict(
        account_id=user_id,
        display_name=person["display_name"],
        city=person["city"],
    )


@app.get("/account/contact")
def contact(user_id: str = Depends(caller)):
    person = existing_user(user_id)
    events.debug("opened contact settings %s", user_id)
    return dict(email=person["email"], phone=person["phone"])


@app.put("/account/contact")
def change_contact(body: ContactChange, user_id: str = Depends(caller)):
    person = existing_user(user_id)
    person["email"], person["phone"] = body.email, body.phone
    events.info("changed contact settings %s", user_id)
    return {"account_id": user_id, "updated": True}


@app.put("/account/password")
def change_password(body: PasswordChange, user_id: str = Depends(caller)):
    existing_user(user_id)["password"] = body.password
    events.info("changed account password %s", user_id)
    return {"account_id": user_id, "updated": True}


@app.post("/messages")
def send_message(body: NewMessage, user_id: str = Depends(caller)):
    existing_user(user_id)
    message_id = uuid4().hex
    db.inboxes[user_id][message_id] = {
        "subject": body.subject,
        "text": body.text,
        "status": "open",
    }
    events.info("created support message %s", message_id)
    return {"message_id": message_id, "status": "open"}


@app.get("/messages")
def inbox(user_id: str = Depends(caller)):
    existing_user(user_id)
    events.debug("opened message index %s", user_id)
    items = []
    for message_id, message in db.inboxes[user_id].items():
        items.append(
            {
                "message_id": message_id,
                "subject": message["subject"],
                "status": message["status"],
            }
        )
    return {"messages": items}


@app.get("/messages/{message_id}")
def message(message_id: str, user_id: str = Depends(caller)):
    existing_user(user_id)
    item = db.inboxes[user_id].get(message_id)
    if item is None:
        raise HTTPException(404, "Message not found")
    events.debug("opened support message %s", message_id)
    return {"message_id": message_id, **item}

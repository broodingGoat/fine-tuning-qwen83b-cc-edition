import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
accounts = {}
messages = {}
next_message_id = itertools.count(1)


class AccountInput(BaseModel):
    display_name: str
    email: str
    phone: str
    password: str
    city: str


class ContactInput(BaseModel):
    email: str
    phone: str


class PasswordInput(BaseModel):
    password: str


class MessageInput(BaseModel):
    subject: str
    text: str


def account_for(user_id):
    account = accounts.get(user_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


@app.post("/accounts")
def create_account(data: AccountInput, x_user_id: str = Header(...)):
    if x_user_id in accounts:
        raise HTTPException(status_code=409, detail="Account already exists")
    accounts[x_user_id] = data.model_dump()
    logger.info("account created: %s", x_user_id)
    # Convenient diagnostic for reviewing newly created accounts.
    logger.debug("new account settings: %s", data.model_dump())
    return {"account_id": x_user_id, "display_name": data.display_name}


@app.get("/account/home")
def account_home(x_user_id: str = Header(...)):
    account = account_for(x_user_id)
    logger.info("account home viewed: %s", x_user_id)
    return {
        "account_id": x_user_id,
        "display_name": account["display_name"],
        "city": account["city"],
    }


@app.get("/account/contact")
def account_contact(x_user_id: str = Header(...)):
    account = account_for(x_user_id)
    logger.info("contact settings viewed: %s", x_user_id)
    return {"email": account["email"], "phone": account["phone"]}


@app.put("/account/contact")
def update_contact(data: ContactInput, x_user_id: str = Header(...)):
    account = account_for(x_user_id)
    account.update(data.model_dump())
    logger.info("contact settings updated: %s", x_user_id)
    return {"account_id": x_user_id, "updated": True}


@app.put("/account/password")
def update_password(data: PasswordInput, x_user_id: str = Header(...)):
    account_for(x_user_id)["password"] = data.password
    logger.info("password updated: %s", x_user_id)
    return {"account_id": x_user_id, "updated": True}


@app.post("/messages")
def create_message(data: MessageInput, x_user_id: str = Header(...)):
    account_for(x_user_id)
    message_id = str(next(next_message_id))
    messages[message_id] = {
        "owner": x_user_id,
        "subject": data.subject,
        "text": data.text,
        "status": "open",
    }
    logger.info("message created: %s", message_id)
    return {"message_id": message_id, "status": "open"}


@app.get("/messages")
def list_messages(x_user_id: str = Header(...)):
    account_for(x_user_id)
    logger.info("message index viewed: %s", x_user_id)
    return {
        "messages": [
            {
                "message_id": message_id,
                "subject": record["subject"],
                "status": record["status"],
            }
            for message_id, record in messages.items()
            if record["owner"] == x_user_id
        ]
    }


@app.get("/messages/{message_id}")
def get_message(message_id: str, x_user_id: str = Header(...)):
    account_for(x_user_id)
    record = messages.get(message_id)
    if record is None or record["owner"] != x_user_id:
        raise HTTPException(status_code=404, detail="Message not found")
    logger.info("message viewed: %s", message_id)
    return {
        "message_id": message_id,
        "subject": record["subject"],
        "text": record["text"],
        "status": record["status"],
    }

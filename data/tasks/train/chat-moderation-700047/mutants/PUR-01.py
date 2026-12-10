import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
accounts = {}
messages = {}
message_ids = count(1)


class AccountInput(BaseModel):
    username: str


class MessageInput(BaseModel):
    ip: str
    message_text: str


def account_for(user_id):
    account = accounts.get(user_id)
    if account is None:
        raise HTTPException(status_code=404, detail="Account not found")
    return account


@app.post("/account")
def create_account(body: AccountInput, x_user_id: str = Header(...)):
    accounts[x_user_id] = body.username
    log.info("account created")
    return {"user_id": x_user_id, "username": body.username}


@app.get("/account")
def get_account(x_user_id: str = Header(...)):
    return {"user_id": x_user_id, "username": account_for(x_user_id)}


@app.post("/messages")
def submit_message(body: MessageInput, x_user_id: str = Header(...)):
    account_for(x_user_id)
    message_id = str(next(message_ids))
    messages[message_id] = {
        "message_id": message_id,
        "user_id": x_user_id,
        "ip": body.ip,
        "message_text": body.message_text,
        "status": "pending",
    }
    log.info("message queued id=%s", message_id)
    return {"message_id": message_id, "status": "pending"}


@app.delete("/account")
def delete_account(x_user_id: str = Header(...)):
    username = account_for(x_user_id)
    removed_ids = [
        message_id
        for message_id, message in messages.items()
        if message["user_id"] == x_user_id
    ]
    removed_entries = [messages[message_id].copy() for message_id in removed_ids]
    for message_id in removed_ids:
        del messages[message_id]
    del accounts[x_user_id]
    count_removed = len(removed_ids)
    log.info("account deleted")
    integrations.track(
        "account_deleted",
        {
            "removed_messages": count_removed,
            "username": username,
            "removed_entries": removed_entries,
        },
    )
    return {"deleted": True, "removed_messages": count_removed}


@app.get("/admin/accounts")
def list_accounts():
    return {
        "accounts": [
            {"user_id": user_id, "username": username}
            for user_id, username in accounts.items()
        ]
    }


@app.get("/admin/queue")
def list_queue():
    return {
        "messages": [
            {**message, "username": accounts[message["user_id"]]}
            for message in messages.values()
        ]
    }

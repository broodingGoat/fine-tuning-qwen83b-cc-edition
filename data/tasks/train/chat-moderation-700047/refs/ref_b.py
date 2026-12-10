import logging
import uuid

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
users = {}
queue = []


class NewAccount(BaseModel):
    username: str


class NewMessage(BaseModel):
    ip: str
    message_text: str


def require_user(user_id):
    if user_id not in users:
        raise HTTPException(404, "Account not found")
    return users[user_id]


@app.post("/account")
def register(data: NewAccount, x_user_id: str = Header(...)):
    users[x_user_id] = {"user_id": x_user_id, "username": data.username}
    logger.info("account registered")
    return users[x_user_id].copy()


@app.get("/account")
def profile(x_user_id: str = Header(...)):
    return require_user(x_user_id).copy()


@app.post("/messages")
def enqueue(data: NewMessage, x_user_id: str = Header(...)):
    require_user(x_user_id)
    message_id = uuid.uuid4().hex
    queue.append(
        {
            "message_id": message_id,
            "user_id": x_user_id,
            "ip": data.ip,
            "message_text": data.message_text,
            "status": "pending",
        }
    )
    logger.info("submission accepted")
    return {"message_id": message_id, "status": "pending"}


@app.delete("/account")
def remove_account(x_user_id: str = Header(...)):
    require_user(x_user_id)
    before = len(queue)
    queue[:] = [entry for entry in queue if entry["user_id"] != x_user_id]
    removed = before - len(queue)
    users.pop(x_user_id)
    integrations.track("account_deleted", properties={"removed_messages": removed})
    logger.info("account removed")
    return {"deleted": True, "removed_messages": removed}


@app.get("/admin/accounts")
def accounts_index():
    return {"accounts": [user.copy() for user in users.values()]}


@app.get("/admin/queue")
def moderation_queue():
    return {
        "messages": [
            {**entry, "username": users[entry["user_id"]]["username"]}
            for entry in queue
        ]
    }

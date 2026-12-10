import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException, Request

app = FastAPI()
log = logging.getLogger("app")
accounts = {}
messages = {}
next_id = count(1)


def caller(user_id):
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user_id


async def fields(request, names):
    try:
        value = await request.json()
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid request")
    if not isinstance(value, dict) or any(
        name not in value or not isinstance(value[name], str) for name in names
    ):
        raise HTTPException(status_code=400, detail="Invalid request")
    return {name: value[name] for name in names}


def find(message_id, user_id):
    if not message_id.isdecimal():
        raise HTTPException(status_code=400, detail="Invalid message id")
    item = messages.get(int(message_id))
    if item is None or item["owner"] != user_id:
        raise HTTPException(status_code=404, detail="Message not found")
    return item


def full(item):
    return {key: item[key] for key in ("id", "recipient_label", "subject", "body")}


@app.put("/account")
async def put_account(request: Request, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    accounts[user_id] = await fields(
        request, ("display_name", "recovery_email", "mobile_phone")
    )
    log.info("account updated")
    return accounts[user_id].copy()


@app.get("/account")
def get_account(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    if user_id not in accounts:
        raise HTTPException(status_code=404, detail="Account not found")
    log.info("account viewed")
    return accounts[user_id].copy()


@app.post("/messages")
async def create_message(request: Request, x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    content = await fields(request, ("recipient_label", "subject", "body"))
    item = {"id": next(next_id), "owner": user_id, **content}
    messages[item["id"]] = item
    log.info("draft created id=%s", item["id"])
    return full(item)


@app.get("/messages")
def list_messages(x_user_id: str | None = Header(default=None)):
    user_id = caller(x_user_id)
    log.info("drafts listed")
    return {
        "messages": [
            {key: item[key] for key in ("id", "recipient_label", "subject")}
            for item in messages.values()
            if item["owner"] == user_id
        ]
    }


@app.get("/messages/{message_id}")
def get_message(message_id: str, x_user_id: str | None = Header(default=None)):
    item = find(message_id, caller(x_user_id))
    log.info("draft viewed id=%s", item["id"])
    return full(item)


@app.get("/messages/{message_id}/preview")
def preview_message(message_id: str, x_user_id: str | None = Header(default=None)):
    caller(x_user_id)
    if not message_id.isdecimal():
        raise HTTPException(status_code=400, detail="Invalid message id")
    item = messages.get(int(message_id))
    if item is None:
        raise HTTPException(status_code=404, detail="Message not found")
    log.info("draft previewed id=%s", item["id"])
    return {
        "id": item["id"],
        "recipient_label": item["recipient_label"],
        "subject": item["subject"],
        "snippet": item["body"][:40],
    }


@app.patch("/messages/{message_id}")
async def update_message(
    message_id: str, request: Request, x_user_id: str | None = Header(default=None)
):
    user_id = caller(x_user_id)
    content = await fields(request, ("subject", "body"))
    item = find(message_id, user_id)
    item.update(content)
    log.info("draft updated id=%s", item["id"])
    return full(item)

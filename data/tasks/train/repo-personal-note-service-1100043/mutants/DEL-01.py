import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")
numbers = count(1)
entries = {}


class NewCredential(BaseModel):
    service_name: str
    login_email: str
    access_key: str
    description: str
    last_used_at: str


class Usage(BaseModel):
    last_used_at: str


def owned(credential_id, user):
    item = entries.get(credential_id)
    if item is None or item["owner"] != user or item.get("deleted", False):
        raise HTTPException(404, "Entry not found")
    return item


def full(item):
    return {
        key: value for key, value in item.items()
        if key not in ("owner", "deleted")
    }


def card(item):
    return {key: item[key] for key in ("id", "service_name", "description", "last_used_at")}


@app.post("/credentials")
def create(body: NewCredential, x_user_id: str = Header(...)):
    credential_id = next(numbers)
    item = {"id": credential_id, "owner": x_user_id, **body.model_dump()}
    entries[credential_id] = item
    logger.info("credential created")
    return card(item)


@app.get("/credentials/export")
def export(x_user_id: str = Header(...)):
    return {"credentials": [full(item) for item in entries.values() if item["owner"] == x_user_id]}


@app.get("/credentials")
def list_credentials(x_user_id: str = Header(...)):
    return [
        card(item) for item in entries.values()
        if item["owner"] == x_user_id and not item.get("deleted", False)
    ]


@app.get("/credentials/{credential_id}")
def detail(credential_id: int, x_user_id: str = Header(...)):
    return full(owned(credential_id, x_user_id))


@app.patch("/credentials/{credential_id}/usage")
def set_usage(credential_id: int, body: Usage, x_user_id: str = Header(...)):
    item = owned(credential_id, x_user_id)
    item["last_used_at"] = body.last_used_at
    logger.info("credential usage updated")
    return {"id": credential_id, "last_used_at": item["last_used_at"]}


@app.delete("/credentials/{credential_id}")
def delete(credential_id: int, x_user_id: str = Header(...)):
    item = owned(credential_id, x_user_id)
    item["deleted"] = True
    logger.info("credential deleted")
    return {"deleted": True}

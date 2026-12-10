import logging
from dataclasses import asdict, dataclass
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
log = logging.getLogger("app")
ids = count(1)
notebooks = {}


class CredentialInput(BaseModel):
    service_name: str
    login_email: str
    access_key: str
    description: str
    last_used_at: str


class UsageInput(BaseModel):
    last_used_at: str


@dataclass
class Credential:
    id: int
    service_name: str
    login_email: str
    access_key: str
    description: str
    last_used_at: str


def find(user_id, credential_id):
    record = notebooks.get(user_id, {}).get(credential_id)
    if record is None:
        raise HTTPException(404, "Entry not found")
    return record


def card(record):
    return {
        "id": record.id,
        "service_name": record.service_name,
        "description": record.description,
        "last_used_at": record.last_used_at,
    }


@app.post("/credentials")
def add(data: CredentialInput, x_user_id: str = Header(...)):
    record = Credential(id=next(ids), **data.model_dump())
    notebooks.setdefault(x_user_id, {})[record.id] = record
    log.info("notebook entry added")
    return card(record)


@app.get("/credentials/export")
def download(x_user_id: str = Header(...)):
    return {
        "credentials": [
            asdict(record) for record in notebooks.get(x_user_id, {}).values()
        ]
    }


@app.get("/credentials")
def index(x_user_id: str = Header(...)):
    return [card(record) for record in notebooks.get(x_user_id, {}).values()]


@app.get("/credentials/{credential_id}")
def show(credential_id: int, x_user_id: str = Header(...)):
    return asdict(find(x_user_id, credential_id))


@app.patch("/credentials/{credential_id}/usage")
def use(credential_id: int, data: UsageInput, x_user_id: str = Header(...)):
    record = find(x_user_id, credential_id)
    record.last_used_at = data.last_used_at
    log.info("notebook usage updated")
    return {"id": record.id, "last_used_at": record.last_used_at}


@app.delete("/credentials/{credential_id}")
def remove(credential_id: int, x_user_id: str = Header(...)):
    find(x_user_id, credential_id)
    del notebooks[x_user_id][credential_id]
    log.info("notebook entry removed")
    return {"deleted": True}

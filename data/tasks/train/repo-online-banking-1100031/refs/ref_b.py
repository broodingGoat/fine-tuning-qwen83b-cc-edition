from dataclasses import dataclass
import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

app = FastAPI()
logger = logging.getLogger("app")


class ProfileInput(BaseModel):
    full_name: str
    street_address: str
    city: str
    occupation: str
    income_source: str
    tax_residency: str
    contact_email: str
    callback_phone: str


class ProfilePatch(BaseModel):
    full_name: Optional[str] = None
    street_address: Optional[str] = None
    city: Optional[str] = None
    occupation: Optional[str] = None
    income_source: Optional[str] = None
    tax_residency: Optional[str] = None
    contact_email: Optional[str] = None
    callback_phone: Optional[str] = None


@dataclass
class Request:
    id: int
    owner: str
    status: str
    profile: dict


class Repository:
    def __init__(self):
        self.items = {}
        self.counter = 0

    def add(self, owner, fields):
        self.counter += 1
        request = Request(self.counter, owner, "draft", fields)
        self.items[request.id] = request
        return request

    def for_user(self, owner):
        return (request for request in self.items.values() if request.owner == owner)

    def find(self, id, owner):
        request = self.items.get(id)
        if request is None or request.owner != owner:
            raise HTTPException(404, "Request not found")
        return request


repository = Repository()


def receipt(request):
    return {"id": request.id, "status": request.status}


@app.post("/profile-updates")
def start(payload: ProfileInput, user: str = Header(alias="X-User-Id")):
    request = repository.add(user, payload.model_dump())
    logger.info("profile update created id=%d", request.id)
    return receipt(request)


@app.get("/profile-updates")
def index(user: str = Header(alias="X-User-Id")):
    return [
        {
            "id": request.id,
            "full_name": request.profile["full_name"],
            "city": request.profile["city"],
            "status": request.status,
        }
        for request in repository.for_user(user)
    ]


@app.get("/profile-updates/{id}")
def show(id: int, user: str = Header(alias="X-User-Id")):
    request = repository.find(id, user)
    return {**receipt(request), **request.profile}


@app.patch("/profile-updates/{id}")
def revise(id: int, payload: ProfilePatch, user: str = Header(alias="X-User-Id")):
    request = repository.find(id, user)
    request.profile.update(payload.model_dump(exclude_unset=True))
    logger.info("profile update edited id=%d", id)
    return receipt(request)


@app.post("/profile-updates/{id}/submit")
def submit(id: int, user: str = Header(alias="X-User-Id")):
    request = repository.find(id, user)
    request.status = "submitted"
    logger.info("profile update submitted id=%d", id)
    return receipt(request)


@app.delete("/profile-updates/{id}")
def discard(id: int, user: str = Header(alias="X-User-Id")):
    repository.find(id, user)
    repository.items.pop(id)
    logger.info("profile update removed id=%d", id)
    return {"deleted": True}

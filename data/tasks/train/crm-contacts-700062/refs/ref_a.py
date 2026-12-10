import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
contacts = {}
next_id = 1


class ContactInput(BaseModel):
    name: str
    email: str
    phone: str
    company: str


class Choice(BaseModel):
    enabled: bool


class Campaign(BaseModel):
    q: str
    company: str
    subject: str
    body: str


@app.exception_handler(RequestValidationError)
async def invalid_input(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request"})


def require_user(user):
    if not user:
        raise HTTPException(status_code=400, detail="Invalid request")
    return user


def get_contact(contact_id, user):
    record = contacts.get(contact_id)
    if record is None or record["owner"] != require_user(user):
        raise HTTPException(status_code=404, detail="Not found")
    return record


def public(record):
    return {field: record[field] for field in ("id", "name", "email", "phone", "company")}


def matches(record, q, company):
    return (
        (not q or any(q.casefold() in str(record[field]).casefold()
                      for field in ("name", "email", "phone", "company")))
        and (not company or record["company"].casefold() == company.casefold())
    )


@app.post("/admin/reset")
def reset():
    global next_id
    contacts.clear()
    next_id = 1
    logger.info("demo_reset")
    return {"ok": True}


@app.post("/contacts")
def add_contact(data: ContactInput, x_user_id: str | None = Header(default=None)):
    global next_id
    owner = require_user(x_user_id)
    record = {"id": next_id, "owner": owner, **data.model_dump(), "enabled": False}
    contacts[next_id] = record
    next_id += 1
    logger.info("contact_created id=%d", record["id"])
    return public(record)


@app.get("/contacts")
def search(q: str = "", company: str = "", x_user_id: str | None = Header(default=None)):
    owner = require_user(x_user_id)
    found = [
        public(record) for record in contacts.values()
        if record["owner"] == owner and matches(record, q, company)
    ]
    logger.info("contacts_searched count=%d", len(found))
    return {"contacts": found}


@app.get("/contacts/{id}")
def detail(id: int, x_user_id: str | None = Header(default=None)):
    record = get_contact(id, x_user_id)
    logger.info("contact_viewed id=%d", id)
    return public(record)


@app.put("/contacts/{id}/offers")
def set_offers(id: int, data: Choice, x_user_id: str | None = Header(default=None)):
    record = get_contact(id, x_user_id)
    record["enabled"] = data.enabled
    logger.info("contact_preference_changed id=%d", id)
    return {"id": id, "enabled": record["enabled"]}


@app.get("/contacts/{id}/offers")
def get_offers(id: int, x_user_id: str | None = Header(default=None)):
    record = get_contact(id, x_user_id)
    return {"id": id, "enabled": record["enabled"]}


@app.post("/campaigns/send")
def send_campaign(data: Campaign, x_user_id: str | None = Header(default=None)):
    owner = require_user(x_user_id)
    sent = 0
    for record in contacts.values():
        if record["owner"] == owner and record["enabled"] and matches(
            record, data.q, data.company
        ):
            integrations.send_email(record["email"], data.subject, data.body)
            sent += 1
    logger.info("campaign_sent count=%d", sent)
    return {"sent": sent}

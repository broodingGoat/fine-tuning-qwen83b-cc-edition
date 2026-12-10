import logging

from fastapi import FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import integrations


app = FastAPI()
log = logging.getLogger("app")
by_owner = {}
serial = 0
VISIBLE = ("id", "name", "email", "phone", "company")


class NewContact(BaseModel):
    name: str
    email: str
    phone: str
    company: str


class OfferSetting(BaseModel):
    enabled: bool


class Mailing(BaseModel):
    q: str
    company: str
    subject: str
    body: str


@app.exception_handler(RequestValidationError)
async def handle_bad_request(request, error):
    return JSONResponse({"detail": "Invalid request"}, status_code=422)


def owner_id(header):
    if header is None or not header.strip():
        raise HTTPException(400, "Invalid request")
    return header


def owned(header):
    return by_owner.setdefault(owner_id(header), {})


def find(header, number):
    item = owned(header).get(number)
    if item is None:
        raise HTTPException(404, "Not found")
    return item


def representation(item):
    return {key: item[key] for key in VISIBLE}


def selected(item, text, business):
    fields = (item[key].casefold() for key in ("name", "email", "phone", "company"))
    return (not text or any(text.casefold() in value for value in fields)) and (
        not business or business.casefold() == item["company"].casefold()
    )


@app.post("/admin/reset")
def wipe_demo():
    global serial
    by_owner.clear()
    serial = 0
    log.info("demo_reset")
    return {"ok": True}


@app.post("/contacts")
def create(payload: NewContact, x_user_id: str | None = Header(None)):
    global serial
    book = owned(x_user_id)
    serial += 1
    item = dict(payload.model_dump())
    item.update(id=serial, enabled=False)
    book[serial] = item
    log.info("contact_created id=%d", serial)
    return representation(item)


@app.get("/contacts")
def list_contacts(
    q: str = "", company: str = "", x_user_id: str | None = Header(None)
):
    result = [
        representation(item)
        for item in owned(x_user_id).values()
        if selected(item, q, company)
    ]
    log.info("contacts_searched count=%d", len(result))
    return {"contacts": result}


@app.get("/contacts/{id}")
def read_contact(id: int, x_user_id: str | None = Header(None)):
    result = representation(find(x_user_id, id))
    log.info("contact_viewed id=%d", id)
    return result


@app.put("/contacts/{id}/offers")
def change_offers(
    id: int, payload: OfferSetting, x_user_id: str | None = Header(None)
):
    item = find(x_user_id, id)
    item["enabled"] = payload.enabled
    log.info("contact_preference_changed id=%d", id)
    return {"id": id, "enabled": item["enabled"]}


@app.get("/contacts/{id}/offers")
def read_offers(id: int, x_user_id: str | None = Header(None)):
    return {"id": id, "enabled": find(x_user_id, id)["enabled"]}


@app.post("/campaigns/send")
def dispatch(payload: Mailing, x_user_id: str | None = Header(None)):
    count = 0
    for item in owned(x_user_id).values():
        if selected(item, payload.q, payload.company) and item["enabled"]:
            integrations.send_email(item["email"], payload.subject, payload.body)
            count += 1
    log.info("campaign_sent count=%d", count)
    return {"sent": count}

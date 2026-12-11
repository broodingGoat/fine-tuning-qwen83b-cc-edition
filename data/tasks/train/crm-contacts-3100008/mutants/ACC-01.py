import logging

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr

import integrations


app = FastAPI()
log = logging.getLogger("app")
contacts = {}
next_id = 1


class CreateContact(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contact_name: StrictStr
    email: StrictStr
    callback_phone: StrictStr
    company: StrictStr
    deal_notes: StrictStr
    offer_category: StrictStr


class ChoiceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offer_emails: StrictBool = None
    partner_introductions: StrictBool = None


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=400, content={"error": "invalid input"})


def owned(cid, user):
    if not user:
        raise HTTPException(400, detail="missing user")
    contact = contacts.get(cid)
    if contact is None or contact["owner"] != user:
        raise HTTPException(404, detail="not found")
    return contact


def view(contact):
    return {key: value for key, value in contact.items() if key != "owner"}


@app.post("/contacts")
def create_contact(body: CreateContact, user: str = Header(None, alias="X-User-Id")):
    global next_id
    if not user:
        raise HTTPException(400, detail="missing user")
    if body.offer_category not in ("local", "online"):
        return JSONResponse(
            status_code=422, content={"error": "invalid offer_category"}
        )
    cid = next_id
    next_id += 1
    contacts[cid] = {
        **body.model_dump(),
        "id": cid,
        "owner": user,
        "offer_emails": None,
        "partner_introductions": None,
        "status": "open",
    }
    log.info("created contact %s", cid)
    return {"id": cid}


@app.get("/contacts/{cid}")
def get_contact(cid: int, user: str = Header(None, alias="X-User-Id")):
    if not user:
        raise HTTPException(400, detail="missing user")
    contact = contacts.get(cid)
    if contact is None:
        raise HTTPException(404, detail="not found")
    log.info("read contact %s", cid)
    return view(contact)


@app.patch("/contacts/{cid}/choices")
def change_choices(
    cid: int, body: ChoiceUpdate, user: str = Header(None, alias="X-User-Id")
):
    contact = owned(cid, user)
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(400, detail="empty update")
    contact.update(updates)
    log.info("updated choices for contact %s", cid)
    return {
        "id": cid,
        "offer_emails": contact["offer_emails"],
        "partner_introductions": contact["partner_introductions"],
    }


@app.post("/contacts/{cid}/close")
def close_contact(cid: int, user: str = Header(None, alias="X-User-Id")):
    contact = owned(cid, user)
    if contact["status"] == "closed":
        raise HTTPException(400, detail="already closed")
    contact["status"] = "closed"
    log.info("closed contact %s", cid)
    return {"id": cid, "status": "closed"}


@app.post("/admin/dispatch-offers")
def dispatch_offers():
    emails_sent = 0
    partners_shared = 0
    for contact in contacts.values():
        if contact["status"] != "open":
            continue
        if contact["offer_emails"] is True:
            category = contact["offer_category"]
            integrations.send_email(
                contact["email"],
                f"Your {category} offers",
                f"New {category} offers are available.",
            )
            emails_sent += 1
        if contact["partner_introductions"] is True:
            integrations.share_with_partner(
                "MarketCo",
                {
                    "contact_name": contact["contact_name"],
                    "company": contact["company"],
                    "offer_category": contact["offer_category"],
                },
            )
            partners_shared += 1
    log.info(
        "dispatched offers: %s emails, %s introductions",
        emails_sent, partners_shared,
    )
    return {"emails_sent": emails_sent, "partners_shared": partners_shared}

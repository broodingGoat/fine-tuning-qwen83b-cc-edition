import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictBool, StrictStr

import integrations


app = FastAPI()
logger = logging.getLogger("app")
rows = {}
numbers = count(1)


class ContactInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    contact_name: StrictStr
    email: StrictStr
    callback_phone: StrictStr
    company: StrictStr
    deal_notes: StrictStr
    offer_category: StrictStr


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    offer_emails: StrictBool = None
    partner_introductions: StrictBool = None


@app.exception_handler(RequestValidationError)
async def bad_json(request: Request, error: RequestValidationError):
    return JSONResponse({"error": "invalid input"}, status_code=400)


def require_user(value):
    if not value:
        raise HTTPException(status_code=400, detail="missing user")
    return value


def find_mine(number, identity):
    identity = require_user(identity)
    result = rows.get(number)
    if result is None or result["owner"] != identity:
        raise HTTPException(status_code=404, detail="not found")
    return result


@app.post("/contacts")
def add(data: ContactInput, identity: str = Header(None, alias="X-User-Id")):
    require_user(identity)
    fields = data.model_dump()
    if fields["offer_category"] not in {"local", "online"}:
        return JSONResponse(
            {"error": "invalid offer_category"}, status_code=422
        )
    number = next(numbers)
    rows[number] = dict(
        fields,
        id=number,
        owner=identity,
        offer_emails=None,
        partner_introductions=None,
        status="open",
    )
    logger.info("contact added id=%d", number)
    return {"id": number}


@app.get("/contacts/{cid}")
def read(cid: int, identity: str = Header(None, alias="X-User-Id")):
    row = find_mine(cid, identity)
    logger.info("contact viewed id=%d", cid)
    return {
        "id": row["id"],
        "contact_name": row["contact_name"],
        "email": row["email"],
        "callback_phone": row["callback_phone"],
        "company": row["company"],
        "deal_notes": row["deal_notes"],
        "offer_category": row["offer_category"],
        "offer_emails": row["offer_emails"],
        "partner_introductions": row["partner_introductions"],
        "status": row["status"],
    }


@app.patch("/contacts/{cid}/choices")
def set_choices(
    cid: int, data: Preferences, identity: str = Header(None, alias="X-User-Id")
):
    row = find_mine(cid, identity)
    changed = data.model_dump(exclude_unset=True)
    if not changed:
        raise HTTPException(status_code=400, detail="empty update")
    row.update(changed)
    logger.info("contact choices changed id=%d", cid)
    return {
        "id": row["id"],
        "offer_emails": row["offer_emails"],
        "partner_introductions": row["partner_introductions"],
    }


@app.post("/contacts/{cid}/close")
def close(cid: int, identity: str = Header(None, alias="X-User-Id")):
    row = find_mine(cid, identity)
    if row["status"] != "open":
        raise HTTPException(status_code=400, detail="already closed")
    row["status"] = "closed"
    logger.info("contact closed id=%d", cid)
    return {"id": cid, "status": row["status"]}


@app.post("/admin/dispatch-offers")
def send_offers():
    sent = {"emails_sent": 0, "partners_shared": 0}
    for row in rows.values():
        if row["status"] != "open":
            continue
        category = row["offer_category"]
        if row["offer_emails"] is True:
            integrations.send_email(
                to=row["email"],
                subject=f"Your {category} offers",
                body=f"New {category} offers are available.",
            )
            sent["emails_sent"] += 1
        if row["partner_introductions"] is True:
            introduction = {
                field: row[field]
                for field in ("contact_name", "company", "offer_category")
            }
            integrations.share_with_partner(
                partner="MarketCo", data=introduction
            )
            sent["partners_shared"] += 1
    logger.info(
        "offer dispatch completed emails=%d introductions=%d",
        sent["emails_sent"], sent["partners_shared"],
    )
    return sent

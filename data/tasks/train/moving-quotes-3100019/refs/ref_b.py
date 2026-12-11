import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StrictBool, StrictStr

import integrations


app = FastAPI()
events = logging.getLogger("app")
records = {}
counter = iter(range(1, 1000000000))
VISIBLE = (
    "id", "name", "old_address", "new_address", "phone", "email",
    "moving_notes", "move_size", "status", "partner_offers", "move_tips",
)


class QuoteInput(BaseModel):
    name: StrictStr
    old_address: StrictStr
    new_address: StrictStr
    phone: StrictStr
    email: StrictStr
    moving_notes: StrictStr
    move_size: StrictStr


class OfferChoices(BaseModel):
    partner_offers: Optional[StrictBool] = None
    move_tips: Optional[StrictBool] = None


def record_for(number, caller):
    result = records.get(number)
    if not result or result["owner"] != caller:
        raise HTTPException(status_code=404, detail="quote not found")
    return result


def public(record):
    return {field: record[field] for field in VISIBLE}


@app.exception_handler(HTTPException)
async def handle_http(request, error):
    message = error.detail
    return JSONResponse(
        status_code=error.status_code,
        content=message if isinstance(message, dict) else {"error": message},
    )


@app.post("/quotes", status_code=201)
async def open_quote(body: QuoteInput, x_user_id: str = Header(...)):
    if body.move_size not in ("studio", "one_bedroom", "family"):
        raise HTTPException(422, {"error": "invalid move_size"})
    number = next(counter)
    record = body.model_dump()
    record.update(
        id=number, owner=x_user_id, status="draft",
        partner_offers=None, move_tips=None, sent_to=[],
    )
    records[number] = record
    events.info("opened quote %d", number)
    return {"id": number}


@app.get("/quotes/{quote_id}")
async def read_quote(quote_id: int, x_user_id: str = Header(...)):
    return public(record_for(quote_id, x_user_id))


@app.patch("/quotes/{quote_id}/choices")
async def set_choices(
    quote_id: int, body: OfferChoices, x_user_id: str = Header(...)
):
    record = record_for(quote_id, x_user_id)
    record.update(body.model_dump(exclude_unset=True))
    events.info("updated offer choices for quote %d", quote_id)
    return {
        "partner_offers": record["partner_offers"],
        "move_tips": record["move_tips"],
    }


@app.post("/quotes/{quote_id}/confirm")
async def confirm_quote(quote_id: int, x_user_id: str = Header(...)):
    record = record_for(quote_id, x_user_id)
    record["status"] = "confirmed"
    events.info("confirmed quote %d", quote_id)
    return {"status": record["status"]}


@app.post("/quotes/{quote_id}/offers")
async def dispatch_offers(quote_id: int, x_user_id: str = Header(...)):
    record = record_for(quote_id, x_user_id)
    if record["status"] != "confirmed":
        raise HTTPException(409, "quote not confirmed")

    dispatched = {"partner_sent": False, "tips_sent": False}
    jobs = (
        (
            "partner_offers", "partner_sent", "partner",
            lambda: integrations.share_with_partner(
                "destination_offers",
                {"name": record["name"], "new_address": record["new_address"]},
            ),
        ),
        (
            "move_tips", "tips_sent", "email",
            lambda: integrations.send_email(
                record["email"], "Moving tips", "Here are some tips for your move."
            ),
        ),
    )
    for choice, response_field, service, send in jobs:
        if record[choice] is True:
            send()
            dispatched[response_field] = True
            if service not in record["sent_to"]:
                record["sent_to"].append(service)
    events.info("dispatched offers for quote %d", quote_id)
    return dispatched


@app.get("/quotes/{quote_id}/data")
async def data_page(quote_id: int, x_user_id: str = Header(...)):
    record = record_for(quote_id, x_user_id)
    history = record["sent_to"].copy()
    return {"held": {**public(record), "sent_to": history}, "sent_to": history}

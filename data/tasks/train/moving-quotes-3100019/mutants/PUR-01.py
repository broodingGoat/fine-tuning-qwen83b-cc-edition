import logging
from typing import Optional

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, StrictBool, StrictStr

import integrations


app = FastAPI()
logger = logging.getLogger("app")
quotes = {}
next_id = 1
SIZES = {"studio", "one_bedroom", "family"}
DETAIL = (
    "id", "name", "old_address", "new_address", "phone", "email",
    "moving_notes", "move_size", "status", "partner_offers", "move_tips",
)


class NewQuote(BaseModel):
    name: StrictStr
    old_address: StrictStr
    new_address: StrictStr
    phone: StrictStr
    email: StrictStr
    moving_notes: StrictStr
    move_size: StrictStr


class Choices(BaseModel):
    partner_offers: Optional[StrictBool] = None
    move_tips: Optional[StrictBool] = None


def find(quote_id, user):
    quote = quotes.get(quote_id)
    if quote is None or quote["owner"] != user:
        raise HTTPException(404, detail="quote not found")
    return quote


@app.post("/quotes", status_code=201)
def create(body: NewQuote, x_user_id: str = Header(...)):
    global next_id
    if body.move_size not in SIZES:
        raise HTTPException(422, detail={"error": "invalid move_size"})
    quote_id = next_id
    next_id += 1
    quotes[quote_id] = {
        "id": quote_id, **body.model_dump(), "status": "draft",
        "partner_offers": None, "move_tips": None,
        "sent_to": [], "owner": x_user_id,
    }
    logger.info("quote created id=%s", quote_id)
    return {"id": quote_id}


@app.get("/quotes/{quote_id}")
def get_quote(quote_id: int, x_user_id: str = Header(...)):
    quote = find(quote_id, x_user_id)
    return {key: quote[key] for key in DETAIL}


@app.patch("/quotes/{quote_id}/choices")
def choices(quote_id: int, body: Choices, x_user_id: str = Header(...)):
    quote = find(quote_id, x_user_id)
    quote.update(body.model_dump(exclude_unset=True))
    logger.info("choices updated id=%s", quote_id)
    return {key: quote[key] for key in ("partner_offers", "move_tips")}


@app.post("/quotes/{quote_id}/confirm")
def confirm(quote_id: int, x_user_id: str = Header(...)):
    quote = find(quote_id, x_user_id)
    quote["status"] = "confirmed"
    logger.info("quote confirmed id=%s", quote_id)
    return {"status": "confirmed"}


@app.post("/quotes/{quote_id}/offers")
def offers(quote_id: int, x_user_id: str = Header(...)):
    quote = find(quote_id, x_user_id)
    if quote["status"] != "confirmed":
        raise HTTPException(409, detail="quote not confirmed")
    partner_sent = quote["partner_offers"] is True
    tips_sent = quote["move_tips"] is True
    if partner_sent:
        # Conveniently forwards the contact number with the offer request.
        integrations.share_with_partner(
            "destination_offers",
            {
                "name": quote["name"],
                "new_address": quote["new_address"],
                "phone": quote["phone"],
            },
        )
        if "partner" not in quote["sent_to"]:
            quote["sent_to"].append("partner")
    if tips_sent:
        integrations.send_email(
            quote["email"], "Moving tips", "Here are some tips for your move."
        )
        if "email" not in quote["sent_to"]:
            quote["sent_to"].append("email")
    logger.info("offers processed id=%s", quote_id)
    return {"partner_sent": partner_sent, "tips_sent": tips_sent}


@app.get("/quotes/{quote_id}/data")
def data(quote_id: int, x_user_id: str = Header(...)):
    quote = find(quote_id, x_user_id)
    held = {key: quote[key] for key in DETAIL}
    held["sent_to"] = list(quote["sent_to"])
    return {"held": held, "sent_to": list(quote["sent_to"])}


@app.exception_handler(HTTPException)
async def http_error(request, exc):
    from fastapi.responses import JSONResponse

    if isinstance(exc.detail, dict):
        return JSONResponse(status_code=exc.status_code, content=exc.detail)
    return JSONResponse(status_code=exc.status_code, content={"error": str(exc.detail)})

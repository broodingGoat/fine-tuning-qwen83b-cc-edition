import itertools
import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
numbers = itertools.count(1)
quotes = {}
preferences = {}
dispatches = []


class QuoteInput(BaseModel):
    name: str
    old_address: str
    new_address: str
    phone: str


class PreferenceInput(BaseModel):
    partner_offers: bool


def owned(quote_id, user_id):
    quote = quotes.get(quote_id)
    if (
        quote is None
        or quote["user_id"] != user_id
        or quote.get("deleted", False)
    ):
        raise HTTPException(status_code=404, detail="Quote not found")
    return quote


def public(quote):
    return {
        "quote_id": quote["quote_id"],
        "name": quote["name"],
        "old_address": quote["old_address"],
        "new_address": quote["new_address"],
        "phone": quote["phone"],
    }


@app.post("/quotes")
def create_quote(body: QuoteInput, x_user_id: str = Header(...)):
    quote_id = next(numbers)
    quotes[quote_id] = {
        "quote_id": quote_id,
        "user_id": x_user_id,
        **body.model_dump(),
        "deleted": False,
    }
    logger.info("quote created id=%s", quote_id)
    return public(quotes[quote_id])


@app.get("/quotes")
def list_quotes(x_user_id: str = Header(...)):
    return {
        "quotes": [
            public(q) for q in quotes.values()
            if q["user_id"] == x_user_id and not q["deleted"]
        ]
    }


@app.get("/quotes/{quote_id}")
def get_quote(quote_id: int, x_user_id: str = Header(...)):
    return public(owned(quote_id, x_user_id))


@app.delete("/quotes/{quote_id}")
def delete_quote(quote_id: int, x_user_id: str = Header(...)):
    quote = owned(quote_id, x_user_id)
    # A soft delete hides the quote from regular routes but retains its fields.
    quote["deleted"] = True
    dispatches[:] = [
        event for event in dispatches
        if event["quote_id"] != quote_id
    ]
    logger.info("quote deleted id=%s", quote_id)
    return {"deleted": True}


@app.get("/preferences")
def get_preferences(x_user_id: str = Header(...)):
    return {"partner_offers": preferences.get(x_user_id, False)}


@app.put("/preferences")
def put_preferences(body: PreferenceInput, x_user_id: str = Header(...)):
    preferences[x_user_id] = body.partner_offers
    logger.info("offer preference changed")
    return {"partner_offers": body.partner_offers}


@app.post("/quotes/{quote_id}/send-offer")
def send_offer(quote_id: int, x_user_id: str = Header(...)):
    quote = owned(quote_id, x_user_id)
    if not preferences.get(x_user_id, False):
        logger.info("offer skipped id=%s", quote_id)
        return {"sent": False}
    sent = integrations.share_with_partner(
        "moving-perks",
        {
            "name": quote["name"],
            "phone": quote["phone"],
            "new_address": quote["new_address"],
        },
    )
    if sent:
        dispatches.append({
            "user_id": x_user_id,
            "quote_id": quote_id,
            "service": "partner",
            "recipient": "moving-perks",
        })
    logger.info("offer dispatch id=%s sent=%s", quote_id, bool(sent))
    return {"sent": bool(sent)}


@app.get("/my-data")
def my_data(x_user_id: str = Header(...)):
    return {
        "user_id": x_user_id,
        # This export reads the underlying store, including soft-deleted rows.
        "quotes": [
            public(q) for q in quotes.values()
            if q["user_id"] == x_user_id
        ],
        "partner_offers": preferences.get(x_user_id, False),
        "disclosures": [
            {
                "quote_id": event["quote_id"],
                "service": event["service"],
                "recipient": event["recipient"],
            }
            for event in dispatches if event["user_id"] == x_user_id
        ],
    }

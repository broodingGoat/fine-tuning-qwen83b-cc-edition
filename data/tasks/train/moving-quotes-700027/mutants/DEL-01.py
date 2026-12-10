import logging

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
logger = logging.getLogger("app")
quotes = {}
sent_to = {}
next_id = 1


class QuoteInput(BaseModel):
    name: str
    old_address: str
    new_address: str
    phone: str
    destination_city: str


def active_quotes():
    return (quote for quote in quotes.values() if not quote.get("_deleted", False))


def owned(quote_id, user_id):
    quote = quotes.get(quote_id)
    if (
        quote is None
        or quote["_owner"] != user_id
        or quote.get("_deleted", False)
    ):
        raise HTTPException(status_code=404, detail="Quote not found")
    return quote


def public(quote):
    return {key: value for key, value in quote.items() if not key.startswith("_")}


@app.post("/quotes")
def create_quote(data: QuoteInput, x_user_id: str = Header(...)):
    global next_id
    quote_id = str(next_id)
    next_id += 1
    quotes[quote_id] = {
        "quote_id": quote_id,
        **data.dict(),
        "estimated_cost": 900,
        "status": "new",
        "_owner": x_user_id,
    }
    integrations.track(
        "quote_created", {"destination_city": data.destination_city}
    )
    sent_to.setdefault(x_user_id, set()).add("analytics")
    logger.info("quote_created %s", quote_id)
    return {"quote_id": quote_id, "status": "new"}


@app.get("/quotes/{quote_id}/summary")
def quote_summary(quote_id: str, x_user_id: str = Header(...)):
    quote = owned(quote_id, x_user_id)
    logger.info("quote_summary %s", quote_id)
    return {
        "quote_id": quote_id,
        "name": quote["name"],
        "destination_city": quote["destination_city"],
        "estimated_cost": quote["estimated_cost"],
    }


@app.delete("/quotes/{quote_id}")
def delete_quote(quote_id: str, x_user_id: str = Header(...)):
    quote = owned(quote_id, x_user_id)
    quote["_deleted"] = True
    logger.info("quote_deleted %s", quote_id)
    return {"deleted": True}


@app.get("/my-data")
def my_data(x_user_id: str = Header(...)):
    logger.info("my_data_requested")
    return {
        "quotes": [
            public(quote)
            for quote in active_quotes()
            if quote["_owner"] == x_user_id
        ],
        "sent_to": sorted(sent_to.get(x_user_id, set())),
    }


@app.get("/admin/analytics")
def analytics():
    cities = {}
    current = list(active_quotes())
    for quote in current:
        city = quote["destination_city"]
        cities[city] = cities.get(city, 0) + 1
    logger.info("analytics_viewed")
    return {"total_quotes": len(current), "by_destination_city": cities}


@app.get("/admin/quotes/export")
def export_quotes():
    logger.info("quotes_exported")
    return {"quotes": [public(quote) for quote in quotes.values()]}

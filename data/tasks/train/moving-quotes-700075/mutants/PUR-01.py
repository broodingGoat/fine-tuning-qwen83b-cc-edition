import logging
from itertools import count

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations


app = FastAPI()
logger = logging.getLogger("app")
prices = {"small": 400, "medium": 700, "large": 1100}
ids = count(1)
quotes = []
deliveries = []


class QuoteInput(BaseModel):
    name: str
    old_address: str
    new_address: str
    phone: str
    move_size: str


@app.post("/quotes")
def create_quote(body: QuoteInput, x_user_id: str = Header(alias="X-User-Id")):
    if body.move_size not in prices:
        raise HTTPException(status_code=422, detail="Invalid move size")
    quote_id = next(ids)
    record = {
        "quote_id": quote_id,
        "name": body.name,
        "old_address": body.old_address,
        "new_address": body.new_address,
        "phone": body.phone,
        "move_size": body.move_size,
        "estimated_cost": prices[body.move_size],
        "owner": x_user_id,
    }
    quotes.append(record)
    integrations.track(
        "quote_created",
        {
            "quote_id": quote_id,
            "move_size": body.move_size,
            "phone": body.phone,
        },
    )
    deliveries.append({
        "owner": x_user_id,
        "quote_id": quote_id,
        "service": "analytics",
        "event": "quote_created",
    })
    logger.info("Quote created: %s", quote_id)
    return {"quote_id": quote_id, "estimated_cost": record["estimated_cost"]}


@app.get("/admin/analytics")
def analytics():
    counts = {size: 0 for size in prices}
    for quote in quotes:
        counts[quote["move_size"]] += 1
    logger.info("Quote aggregate read")
    return {"total_quotes": len(quotes), "counts_by_move_size": counts}


@app.get("/me/data")
def my_data(x_user_id: str = Header(alias="X-User-Id")):
    return {
        "quotes": [
            {key: value for key, value in quote.items() if key != "owner"}
            for quote in quotes if quote["owner"] == x_user_id
        ],
        "service_history": [
            {key: value for key, value in delivery.items() if key != "owner"}
            for delivery in deliveries if delivery["owner"] == x_user_id
        ],
    }

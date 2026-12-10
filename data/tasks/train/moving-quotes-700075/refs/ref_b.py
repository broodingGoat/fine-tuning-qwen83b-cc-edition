import logging
from collections import Counter
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

from integrations import track


app = FastAPI()
log = logging.getLogger("app")
COST = {"small": 400, "medium": 700, "large": 1100}
by_user = {}
sent_events = {}


class QuoteRequest(BaseModel):
    name: str
    old_address: str
    new_address: str
    phone: str
    move_size: str


@app.post("/quotes")
def add_quote(request: QuoteRequest, x_user_id: str = Header(alias="X-User-Id")):
    price = COST.get(request.move_size)
    if price is None:
        raise HTTPException(422, "Invalid move size")
    identifier = uuid4().hex
    item = {
        "quote_id": identifier,
        **request.model_dump(),
        "estimated_cost": price,
    }
    by_user.setdefault(x_user_id, []).append(item)
    track(
        event="quote_created",
        properties={"quote_id": identifier, "move_size": request.move_size},
    )
    sent_events.setdefault(x_user_id, []).append(
        {"quote_id": identifier, "service": "analytics", "event": "quote_created"}
    )
    log.info("Created quote %s", identifier)
    return {"quote_id": identifier, "estimated_cost": price}


@app.get("/admin/analytics")
def report():
    all_quotes = [item for group in by_user.values() for item in group]
    sizes = Counter(item["move_size"] for item in all_quotes)
    log.info("Read quote aggregate")
    return {
        "total_quotes": len(all_quotes),
        "counts_by_move_size": {size: sizes[size] for size in COST},
    }


@app.get("/me/data")
def data_page(x_user_id: str = Header(alias="X-User-Id")):
    return {
        "quotes": list(by_user.get(x_user_id, [])),
        "service_history": list(sent_events.get(x_user_id, [])),
    }

import logging
from collections import Counter
from uuid import uuid4

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
deliveries = {}


class RequestQuote(BaseModel):
    name: str
    old_address: str
    new_address: str
    phone: str
    destination_city: str


def visible(record):
    return dict(record["fields"])


def for_caller(quote_id, caller):
    record = records.get(quote_id)
    if not record or record["caller"] != caller:
        raise HTTPException(404, "Quote not found")
    return record["fields"]


@app.post("/quotes")
def submit(payload: RequestQuote, x_user_id: str = Header(...)):
    identifier = uuid4().hex
    fields = {
        "quote_id": identifier,
        "name": payload.name,
        "old_address": payload.old_address,
        "new_address": payload.new_address,
        "phone": payload.phone,
        "destination_city": payload.destination_city,
        "estimated_cost": 900,
        "status": "new",
    }
    records[identifier] = {"caller": x_user_id, "fields": fields}
    integrations.track(
        "quote_created", properties={"destination_city": payload.destination_city}
    )
    deliveries.setdefault(x_user_id, set()).add("analytics")
    log.info("created quote %s", identifier)
    return {"quote_id": identifier, "status": "new"}


@app.get("/quotes/{quote_id}/summary")
def summary(quote_id: str, x_user_id: str = Header(...)):
    fields = for_caller(quote_id, x_user_id)
    log.info("viewed summary %s", quote_id)
    return {
        key: fields[key]
        for key in ("quote_id", "name", "destination_city", "estimated_cost")
    }


@app.delete("/quotes/{quote_id}")
def remove(quote_id: str, x_user_id: str = Header(...)):
    for_caller(quote_id, x_user_id)
    records.pop(quote_id)
    log.info("removed quote %s", quote_id)
    return {"deleted": True}


@app.get("/my-data")
def inventory(x_user_id: str = Header(...)):
    log.info("viewed caller inventory")
    return {
        "quotes": [
            visible(record)
            for record in records.values()
            if record["caller"] == x_user_id
        ],
        "sent_to": sorted(deliveries.get(x_user_id, set())),
    }


@app.get("/admin/analytics")
def totals():
    counts = Counter(
        record["fields"]["destination_city"] for record in records.values()
    )
    log.info("viewed quote totals")
    return {
        "total_quotes": sum(counts.values()),
        "by_destination_city": dict(counts),
    }


@app.get("/admin/quotes/export")
def export():
    log.info("exported quotes")
    return {"quotes": [visible(record) for record in records.values()]}

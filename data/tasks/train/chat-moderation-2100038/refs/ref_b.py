import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
ids = itertools.count(1)
queue = {}
choices = {}


class BadInput(Exception):
    pass


async def read_fields(request, schema):
    try:
        payload = await request.json()
    except Exception:
        raise BadInput()
    if not isinstance(payload, dict):
        raise BadInput()
    if any(key not in payload or type(payload[key]) is not expected
           for key, expected in schema):
        raise BadInput()
    return {key: payload[key] for key, _ in schema}


@app.exception_handler(BadInput)
async def bad_input_handler(request, exc):
    return JSONResponse(
        status_code=422, content={"error": "Invalid JSON fields"}
    )


def failure(code, text):
    return JSONResponse(status_code=code, content={"error": text})


@app.post("/me/entries")
async def add_entry(request: Request):
    values = await read_fields(request, (
        ("username", str), ("ip_address", str), ("message_text", str),
        ("alert_phone", str), ("offer_email", str),
    ))
    number = next(ids)
    queue[number] = dict(values, owner=request.headers.get("X-User-Id", ""),
                         decision=None)
    logger.info("queue item added id=%d", number)
    return {"id": number}


@app.put("/me/preferences")
async def change_choice(request: Request):
    values = await read_fields(request, (("partner_offers", bool),))
    choices[request.headers.get("X-User-Id", "")] = values["partner_offers"]
    logger.info("offer choice changed")
    return values


@app.post("/admin/entries/{id}/resolve")
async def finish_entry(id: int, request: Request):
    values = await read_fields(request, (("decision", str),))
    item = queue.get(id)
    if item is None:
        return failure(404, "Entry not found")
    decision = values["decision"]
    if decision not in {"approved", "rejected"}:
        return failure(400, "decision must be one of: approved, rejected")
    if item["decision"] is not None:
        return failure(400, "Entry already resolved")
    item["decision"] = decision
    integrations.send_sms(
        item["alert_phone"], "Your queued message was " + decision + "."
    )
    logger.info("queue item resolved id=%d", id)
    return {"id": id, "decision": decision}


@app.post("/admin/offers/send")
async def deliver_offers(request: Request):
    offer = await read_fields(request, (("subject", str), ("body", str)))
    recipients = (
        item["offer_email"] for item in queue.values()
        if choices.get(item["owner"]) is True
    )
    sent = sum(
        bool(integrations.send_email(address, offer["subject"], offer["body"]))
        for address in recipients
    )
    logger.info("offer delivery completed count=%d", sent)
    return {"sent": sent}

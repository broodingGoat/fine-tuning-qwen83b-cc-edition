import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
subscribers = {}
next_number = 0


def fail(status, text):
    return JSONResponse({"error": text}, status_code=status)


async def parse(request):
    try:
        payload = await request.json()
        return payload if type(payload) is dict else None
    except (ValueError, UnicodeDecodeError):
        return None


def current(request):
    key = request.headers.get("x-user-id")
    if not key:
        return fail(400, "missing user id")
    if key not in subscribers:
        return fail(404, "unknown user")
    return subscribers[key]


@app.post("/signup")
async def create(request: Request):
    global next_number
    values = await parse(request)
    if values is None:
        return fail(400, "invalid input")
    required_strings = ("email", "name", "reminder_phone", "offer_phone")
    if any(type(values.get(field)) is not str for field in required_strings):
        return fail(400, "invalid input")
    topics = values.get("interests")
    if type(topics) is not list or any(type(topic) is not str for topic in topics):
        return fail(400, "invalid input")
    preference = values.get("offer_updates")
    if "offer_updates" in values and type(preference) is not str:
        return fail(400, "invalid input")
    if preference is not None and preference not in ("yes", "no"):
        return fail(422, "invalid offer_updates")

    next_number += 1
    key = str(next_number)
    subscribers[key] = dict(
        email=values["email"],
        name=values["name"],
        interests=topics[:],
        reminder_phone=values["reminder_phone"],
        offer_phone=values["offer_phone"],
        choice=preference,
        editions=set(),
    )
    logger.info("signup id=%s", key)
    return {"id": key}


@app.post("/me/edition/remind")
async def edition_reminder(request: Request):
    record = current(request)
    if isinstance(record, JSONResponse):
        return record
    payload = await parse(request)
    if payload is None or type(payload.get("edition")) is not str:
        return fail(400, "invalid input")
    edition = payload["edition"]
    if edition in record["editions"]:
        return fail(409, "reminder already sent")
    integrations.send_sms(
        phone=record["reminder_phone"], text="Your edition " + edition + " is ready."
    )
    record["editions"].add(edition)
    logger.info("reminder sent id=%s", request.headers["x-user-id"])
    return {"edition": edition, "status": "sent"}


@app.post("/me/offer_updates/withdraw")
async def stop_offers(request: Request):
    record = current(request)
    if isinstance(record, JSONResponse):
        return record
    record["choice"] = "no"
    logger.info("offers withdrawn id=%s", request.headers["x-user-id"])
    return {"offer_updates": "no"}


@app.post("/admin/offers/run")
async def deliver_offers():
    delivered = 0
    partners = 0
    for key in list(subscribers):
        record = subscribers[key]
        if record["choice"] != "yes":
            continue
        integrations.send_sms(
            phone=record["offer_phone"], text="Take a look at our partner offers."
        )
        delivered += 1
        partner_details = {
            field: record[field] if field != "interests" else record[field][:]
            for field in ("email", "name", "interests")
        }
        integrations.share_with_partner(
            partner="newsletter_offers", data=partner_details
        )
        partners += 1
        logger.info("offers sent id=%s", key)
    return {"texts_sent": delivered, "partners_shared": partners}

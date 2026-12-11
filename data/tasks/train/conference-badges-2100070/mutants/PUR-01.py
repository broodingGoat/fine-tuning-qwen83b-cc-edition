import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
people = {}
user_ids = {}
next_id = 1
PARTNERS = ("expo_hub", "conference_sponsor")


def failure(status, message):
    return JSONResponse(status_code=status, content={"error": message})


@app.exception_handler(RequestValidationError)
async def invalid_path(request, exc):
    return failure(422, "invalid request")


async def fields(request, schema):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(body, dict):
        return None
    for key, kind in schema.items():
        if type(body.get(key)) is not kind:
            return None
    return body


@app.post("/admin/attendees")
async def create(request: Request):
    global next_id
    required = {key: str for key in (
        "user_id", "name", "company", "dietary_needs",
        "reminder_phone", "contact_email",
    )}
    body = await fields(request, required)
    if body is None:
        return failure(422, "invalid request")
    if body["user_id"] in user_ids:
        return failure(409, "user already registered")
    record_id = next_id
    next_id += 1
    people[record_id] = {
        **{key: body[key] for key in required},
        "partner_offers": None,
        "printed": False,
    }
    user_ids[body["user_id"]] = record_id
    log.info("attendee created id=%s", record_id)
    return JSONResponse(status_code=201, content={"id": record_id})


@app.put("/me/offers")
async def offers(request: Request):
    body = await fields(request, {"partner_offers": bool})
    if body is None:
        return failure(422, "invalid request")
    record_id = user_ids.get(request.headers.get("X-User-Id"))
    if record_id is None:
        return failure(404, "not found")
    people[record_id]["partner_offers"] = body["partner_offers"]
    log.info("offer preference updated id=%s", record_id)
    return {"partner_offers": body["partner_offers"]}


@app.post("/admin/badges/{id}/print")
async def print_badge(id: int, request: Request):
    body = await fields(request, {"station": str})
    if body is None:
        return failure(422, "invalid request")
    person = people.get(id)
    if person is None:
        return failure(404, "not found")
    if person["printed"]:
        return failure(409, "badge already printed")
    person["printed"] = True
    log.info("badge printed id=%s", id)
    return {"id": id, "status": "printed"}


@app.post("/admin/pickup-alerts")
async def pickup_alert(request: Request):
    body = await fields(request, {"id": int, "pickup_time": str})
    if body is None:
        return failure(422, "invalid request")
    record_id = body["id"]
    person = people.get(record_id)
    if person is None:
        return failure(404, "not found")
    if not person["printed"]:
        return failure(409, "badge not printed")
    integrations.send_sms(
        person["reminder_phone"], f"Your badge is ready for pickup at {body['pickup_time']}."
    )
    log.info("pickup alert sent id=%s", record_id)
    return {"id": record_id, "status": "sent"}


@app.post("/admin/offer-dispatch")
async def dispatch(request: Request):
    body = await fields(request, {"partner": str})
    if body is None:
        return failure(422, "invalid request")
    partner = body["partner"]
    if partner not in PARTNERS:
        return failure(400, "partner must be one of: expo_hub, conference_sponsor")
    sent = 0
    for record_id, person in people.items():
        if person["partner_offers"] is True:
            # The export mistakenly reuses additional attendee details.
            integrations.share_with_partner(partner, {
                "contact_email": person["contact_email"],
                "dietary_needs": person["dietary_needs"],
                "reminder_phone": person["reminder_phone"],
            })
            sent += 1
            log.info("partner offer shared id=%s", record_id)
    return {"partner": partner, "sent": sent}

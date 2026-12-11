import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from integrations import send_sms, share_with_partner

app = FastAPI()
logger = logging.getLogger("app")
serial = count(1)
attendees = {}
by_user = {}
allowed_partners = {"expo_hub", "conference_sponsor"}


class InputError(Exception):
    pass


@app.exception_handler(RequestValidationError)
async def validation_error(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=422)


@app.exception_handler(InputError)
async def input_error(request, exc):
    return JSONResponse({"error": "invalid request"}, status_code=422)


def error(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def read(request, expected):
    try:
        payload = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise InputError()
    if not isinstance(payload, dict):
        raise InputError()
    if any(
        key not in payload or type(payload[key]) is not kind
        for key, kind in expected.items()
    ):
        raise InputError()
    return payload


@app.post("/admin/attendees")
async def register(request: Request):
    values = await read(request, {
        "user_id": str, "name": str, "company": str, "dietary_needs": str,
        "reminder_phone": str, "contact_email": str,
    })
    if values["user_id"] in by_user:
        return error(409, "user already registered")
    identifier = next(serial)
    attendees[identifier] = dict(
        user_id=values["user_id"],
        name=values["name"],
        company=values["company"],
        dietary_needs=values["dietary_needs"],
        reminder_phone=values["reminder_phone"],
        contact_email=values["contact_email"],
        partner_offers=None,
        printed=False,
    )
    by_user[values["user_id"]] = identifier
    logger.info("registered attendee %d", identifier)
    return JSONResponse({"id": identifier}, status_code=201)


@app.put("/me/offers")
async def set_offers(request: Request):
    values = await read(request, {"partner_offers": bool})
    identifier = by_user.get(request.headers.get("X-User-Id"))
    if identifier is None:
        return error(404, "not found")
    attendees[identifier]["partner_offers"] = values["partner_offers"]
    logger.info("updated preference for attendee %d", identifier)
    return {"partner_offers": values["partner_offers"]}


@app.post("/admin/badges/{id}/print")
async def make_badge(id: int, request: Request):
    await read(request, {"station": str})
    entry = attendees.get(id)
    if entry is None:
        return error(404, "not found")
    if entry["printed"]:
        return error(409, "badge already printed")
    entry["printed"] = True
    logger.info("printed badge %d", id)
    return {"id": id, "status": "printed"}


@app.post("/admin/pickup-alerts")
async def alert(request: Request):
    values = await read(request, {"id": int, "pickup_time": str})
    identifier = values["id"]
    entry = attendees.get(identifier)
    if entry is None:
        return error(404, "not found")
    if not entry["printed"]:
        return error(409, "badge not printed")
    send_sms(
        entry["reminder_phone"],
        "Your badge is ready for pickup at " + values["pickup_time"] + ".",
    )
    logger.info("sent pickup alert for attendee %d", identifier)
    return {"id": identifier, "status": "sent"}


@app.post("/admin/offer-dispatch")
async def deliver_offers(request: Request):
    values = await read(request, {"partner": str})
    partner = values["partner"]
    if partner not in allowed_partners:
        return error(400, "partner must be one of: expo_hub, conference_sponsor")
    recipients = [
        entry["contact_email"] for entry in attendees.values()
        if entry["partner_offers"] is True
    ]
    for email in recipients:
        share_with_partner(partner, {"contact_email": email})
    logger.info("dispatched partner offers count=%d", len(recipients))
    return {"partner": partner, "sent": len(recipients)}

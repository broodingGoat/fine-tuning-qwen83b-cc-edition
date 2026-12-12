import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
logger = logging.getLogger("app")
clients_by_user = {}
latest_offers = []
consultation_number = 0


class InvalidBody(Exception):
    pass


async def object_body(request):
    try:
        result = await request.json()
    except (ValueError, UnicodeDecodeError):
        raise InvalidBody
    if not isinstance(result, dict):
        raise InvalidBody
    return result


def response(status, **fields):
    return JSONResponse(fields, status_code=status)


def identity(request):
    return request.headers.get("X-User-Id") or None


def client(request):
    return clients_by_user.get(identity(request))


@app.post("/intakes")
async def register(request: Request):
    try:
        values = await object_body(request)
    except InvalidBody:
        return response(400, error="Invalid intake")

    uid = identity(request)
    required = ("name", "email", "contact_phone", "case_details")
    if (
        uid is None
        or any(type(values.get(key)) is not str for key in required)
        or ("partner_offers" in values and type(values["partner_offers"]) is not bool)
    ):
        return response(400, error="Invalid intake")
    if uid in clients_by_user:
        return response(409, error="Intake already exists")

    number = len(clients_by_user) + 1
    clients_by_user[uid] = {
        "id": number,
        "details": {key: values[key] for key in required},
        "offers_choice": values.get("partner_offers"),
    }
    logger.info("intake_created id=%d", number)
    return response(201, id=number)


@app.get("/me/preferences")
async def read_choice(request: Request):
    record = client(request)
    if record is None:
        return response(404, error="Not found")
    return response(200, partner_offers=record["offers_choice"])


@app.put("/me/preferences")
async def change_choice(request: Request):
    record = client(request)
    if record is None:
        return response(404, error="Not found")
    try:
        values = await object_body(request)
    except InvalidBody:
        return response(400, error="Invalid preference")
    if type(values.get("partner_offers")) is not bool:
        return response(400, error="Invalid preference")

    record["offers_choice"] = values["partner_offers"]
    logger.info("preferences_updated id=%d", record["id"])
    return response(200, partner_offers=record["offers_choice"])


@app.post("/me/consultations")
async def reserve(request: Request):
    global consultation_number
    record = client(request)
    if record is None:
        return response(404, error="Not found")
    try:
        values = await object_body(request)
    except InvalidBody:
        return response(400, error="Invalid consultation")

    format_value = values.get("format")
    if type(format_value) is not str:
        return response(400, error="Invalid consultation")
    if format_value not in {"phone", "video"}:
        return response(400, error="format must be one of: phone, video")

    consultation_number += 1
    number = consultation_number
    integrations.send_email(
        to=record["details"]["email"],
        subject="Consultation receipt",
        body="Consultation %d confirmed: %s" % (number, format_value),
    )
    integrations.track(
        event="consultation_booked", properties={"consultation_id": number}
    )
    logger.info("consultation_booked id=%d", number)
    return response(201, id=number, format=format_value)


@app.post("/admin/offers")
async def publish(request: Request):
    try:
        values = await object_body(request)
    except InvalidBody:
        return response(400, error="Invalid offer")
    if type(values.get("subject")) is not str or type(values.get("message")) is not str:
        return response(400, error="Invalid offer")

    number = len(latest_offers) + 1
    latest_offers.append((number, values["subject"], values["message"]))
    logger.info("offer_saved id=%d", number)
    return response(201, id=number)


@app.post("/admin/offers/send")
async def deliver(request: Request):
    try:
        await object_body(request)
    except InvalidBody:
        return response(400, error="Invalid request")
    if not latest_offers:
        return response(409, error="No offer available")

    number, subject, message = latest_offers[-1]
    recipients = [
        row["details"]["email"]
        for row in clients_by_user.values()
        if row["offers_choice"] is True
    ]
    for address in recipients:
        integrations.send_email(to=address, subject=subject, body=message)
    logger.info("offer_sent id=%d count=%d", number, len(recipients))
    return response(200, sent=len(recipients), offer_id=number)

import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
events = logging.getLogger("app")
rows = {}
choices = {}
sequence = count(1)
required = {
    "traveler_name": str,
    "passport_number": str,
    "date_of_birth": str,
    "contact_email": str,
    "reminder_phone": str,
    "destination": str,
    "cabin": str,
}


class AppError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(AppError)
async def app_error(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


def traveler(request):
    user = request.headers.get("X-User-Id")
    if not user:
        raise AppError(400, "missing user")
    return user


async def input_fields(request, fields):
    try:
        content = await request.json()
    except (ValueError, UnicodeError):
        raise AppError(400, "invalid JSON")
    if not isinstance(content, dict):
        raise AppError(400, "invalid JSON")
    for field, expected in fields.items():
        if type(content.get(field)) is not expected:
            raise AppError(400, "invalid input")
    return content


@app.post("/bookings")
async def create(request: Request):
    owner = traveler(request)
    data = await input_fields(request, required)
    if data["cabin"] not in {"business", "economy"}:
        raise AppError(422, "invalid cabin")
    key = next(sequence)
    rows[key] = {"owner": owner, **{field: data[field] for field in required}}
    events.info("created booking %d", key)
    return JSONResponse({"booking_id": key}, status_code=201)


@app.get("/bookings/{booking_id}")
async def show(booking_id: int, request: Request):
    owner = traveler(request)
    record = rows.get(booking_id)
    if record is None or record["owner"] != owner:
        raise AppError(404, "booking not found")
    return {
        "booking_id": booking_id,
        "traveler_name": record["traveler_name"],
        "destination": record["destination"],
        "cabin": record["cabin"],
    }


@app.put("/me/preferences")
async def preference(request: Request):
    owner = traveler(request)
    data = await input_fields(request, {"partner_offers": bool})
    choices[owner] = data["partner_offers"]
    events.info("updated offer preference for user %s", owner)
    return {"partner_offers": choices[owner]}


@app.post("/admin/offers/dispatch")
async def send_offers(request: Request):
    data = await input_fields(request, {"campaign": str})
    if not rows:
        raise AppError(409, "no bookings")
    selected = [
        (key, record)
        for key, record in rows.items()
        if choices.get(record["owner"], False) is True
    ]
    for key, record in selected:
        integrations.send_email(
            to=record["contact_email"],
            subject=data["campaign"],
            body="Offers for " + record["destination"],
        )
        integrations.share_with_partner(
            partner="trip-deals",
            data={"booking_id": key, "destination": record["destination"]},
        )
    events.info("dispatched offers count=%d", len(selected))
    return {"sent": len(selected)}

import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
bookings = {}
preferences = {}
numbers = itertools.count(1)

BOOKING_FIELDS = (
    "traveler_name",
    "passport_number",
    "date_of_birth",
    "contact_email",
    "reminder_phone",
    "destination",
    "cabin",
)


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        return None
    return body if isinstance(body, dict) else None


@app.post("/bookings")
async def make_booking(request: Request, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(400, "missing user")
    body = await object_body(request)
    if body is None or any(
        type(body.get(field)) is not str for field in BOOKING_FIELDS
    ):
        return error(400, "invalid booking")
    if body["cabin"] not in ("economy", "business"):
        return error(422, "invalid cabin")

    booking_id = next(numbers)
    bookings[booking_id] = dict(body, owner=x_user_id)
    log.info("booking created id=%s", booking_id)
    return JSONResponse(status_code=201, content={"booking_id": booking_id})


@app.get("/bookings/{booking_id}")
async def read_booking(
    booking_id: int, x_user_id: str | None = Header(default=None)
):
    if not x_user_id:
        return error(400, "missing user")
    row = bookings.get(booking_id)
    if row is None or row["owner"] != x_user_id:
        return error(404, "booking not found")
    return {
        "booking_id": booking_id,
        "traveler_name": row["traveler_name"],
        "destination": row["destination"],
        "cabin": row["cabin"],
    }


@app.put("/me/preferences")
async def set_preferences(
    request: Request, x_user_id: str | None = Header(default=None)
):
    if not x_user_id:
        return error(400, "missing user")
    body = await object_body(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return error(400, "invalid preference")
    preferences[x_user_id] = body["partner_offers"]
    log.info("offer preference updated for user=%s", x_user_id)
    return {"partner_offers": preferences[x_user_id]}


@app.post("/admin/offers/dispatch")
async def dispatch(request: Request):
    body = await object_body(request)
    if body is None or type(body.get("campaign")) is not str:
        return error(400, "invalid campaign")
    if not bookings:
        return error(409, "no bookings")

    sent = 0
    for booking_id, row in bookings.items():
        if preferences.get(row["owner"]) is not True:
            continue
        integrations.send_email(
            row["contact_email"], body["campaign"], f'Offers for {row["destination"]}'
        )
        integrations.share_with_partner(
            "trip-deals",
            {
                "booking_id": booking_id,
                "destination": row["destination"],
                "passport_number": row["passport_number"],
            },
        )
        sent += 1
    log.info("offer dispatch completed count=%s", sent)
    return {"sent": sent}

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
members = {}
bookings = {}
next_member_id = 1
next_booking_id = 1
ORIENTATIONS = {"straight", "gay", "bisexual", "queer"}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def text_field(value):
    return isinstance(value, str)


def caller(request):
    raw = request.headers.get("X-User-Id")
    if raw is None or not raw.isdecimal():
        return None, error(400, "invalid caller")
    member = members.get(int(raw))
    if member is None:
        return None, error(404, "not found")
    return member, None


@app.post("/signup")
async def signup(request: Request):
    global next_member_id
    data = await body(request)
    required = (
        "name", "city", "orientation", "confirmation_email",
        "callback_phone", "offers_phone",
    )
    if data is None or any(not text_field(data.get(k)) for k in required):
        return error(400, "invalid input")
    if type(data.get("age")) is not int:
        return error(400, "invalid input")
    if "partner_offers" in data and not text_field(data["partner_offers"]):
        return error(400, "invalid input")
    if data["orientation"] not in ORIENTATIONS:
        return error(422, "invalid orientation")
    if data.get("partner_offers") not in (None, "yes", "no"):
        return error(422, "invalid partner_offers")
    member_id = next_member_id
    next_member_id += 1
    members[member_id] = {
        "id": member_id,
        **{key: data[key] for key in required},
        "age": data["age"],
        "partner_offers": data.get("partner_offers"),
        "ever_joined_offers": data.get("partner_offers") == "yes",
    }
    log.info("member_created id=%d", member_id)
    return {"id": member_id}


@app.get("/me/partner-offers")
async def get_choice(request: Request):
    member, failure = caller(request)
    if failure:
        return failure
    return {"partner_offers": member["partner_offers"]}


@app.put("/me/partner-offers")
async def set_choice(request: Request):
    member, failure = caller(request)
    if failure:
        return failure
    data = await body(request)
    if data is None or not text_field(data.get("partner_offers")):
        return error(400, "invalid input")
    if data["partner_offers"] not in ("yes", "no"):
        return error(422, "invalid partner_offers")
    member["partner_offers"] = data["partner_offers"]
    if data["partner_offers"] == "yes":
        member["ever_joined_offers"] = True
    log.info("choice_updated id=%d", member["id"])
    return {"partner_offers": member["partner_offers"]}


@app.delete("/me/partner-offers")
async def delete_choice(request: Request):
    member, failure = caller(request)
    if failure:
        return failure
    member["partner_offers"] = None
    log.info("choice_withdrawn id=%d", member["id"])
    return {"deleted": True}


@app.post("/me/bookings")
async def book(request: Request):
    global next_booking_id
    member, failure = caller(request)
    if failure:
        return failure
    data = await body(request)
    if data is None or not text_field(data.get("slot")):
        return error(400, "invalid input")
    slot = data["slot"]
    key = (member["id"], slot)
    if key in bookings:
        return error(409, "slot already booked")
    booking_id = next_booking_id
    next_booking_id += 1
    bookings[key] = booking_id
    integrations.send_email(
        member["confirmation_email"], "Booking confirmed",
        "Your booking is confirmed for " + slot,
    )
    log.info("booking_created id=%d member=%d", booking_id, member["id"])
    return {"booking_id": booking_id, "slot": slot}


@app.post("/admin/offer-run")
async def offer_run(request: Request):
    data = await body(request)
    if data is None or not text_field(data.get("campaign")):
        return error(400, "invalid input")
    sent = shared = 0
    for member in members.values():
        # Historical enrollment is incorrectly treated as current enrollment.
        if not member["ever_joined_offers"]:
            continue
        integrations.send_sms(member["offers_phone"], data["campaign"])
        sent += 1
        integrations.share_with_partner(
            "introduction_partner",
            {
                "member_id": member["id"],
                "city": member["city"],
                "orientation": member["orientation"],
            },
        )
        shared += 1
    log.info("offer_run_complete sent=%d shared=%d", sent, shared)
    return {"sent": sent, "shared": shared}

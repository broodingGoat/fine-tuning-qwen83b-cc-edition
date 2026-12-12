import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from integrations import send_email, send_sms, share_with_partner


app = FastAPI()
logger = logging.getLogger("app")
people = {}
reservations = {}
person_numbers = count(1)
reservation_numbers = count(1)
allowed_orientations = ("straight", "gay", "bisexual", "queer")


def problem(code, description):
    return JSONResponse({"error": description}, status_code=code)


async def payload(request):
    try:
        result = await request.json()
        return result if type(result) is dict else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def valid_strings(record, keys):
    return all(type(record.get(key)) is str for key in keys)


def current(request):
    identifier = request.headers.get("X-User-Id", "")
    if not identifier.isdigit():
        return problem(400, "invalid caller")
    return people.get(int(identifier)) or problem(404, "not found")


def is_problem(value):
    return isinstance(value, JSONResponse)


@app.post("/signup")
async def create(request: Request):
    values = await payload(request)
    strings = (
        "name", "city", "orientation", "confirmation_email",
        "callback_phone", "offers_phone",
    )
    if not valid_strings(values, strings) or type(values.get("age")) is not int:
        return problem(400, "invalid input")
    if "partner_offers" in values and type(values["partner_offers"]) is not str:
        return problem(400, "invalid input")
    if values["orientation"] not in allowed_orientations:
        return problem(422, "invalid orientation")
    preference = values.get("partner_offers")
    if preference is not None and preference not in ("yes", "no"):
        return problem(422, "invalid partner_offers")
    identifier = next(person_numbers)
    people[identifier] = {
        **{key: values[key] for key in strings},
        "age": values["age"],
        "id": identifier,
        "partner_offers": preference,
    }
    logger.info("signup id=%s", identifier)
    return {"id": identifier}


@app.get("/me/partner-offers")
async def view_preference(request: Request):
    person = current(request)
    if is_problem(person):
        return person
    return {"partner_offers": person["partner_offers"]}


@app.put("/me/partner-offers")
async def update_preference(request: Request):
    person = current(request)
    if is_problem(person):
        return person
    values = await payload(request)
    if not valid_strings(values, ("partner_offers",)):
        return problem(400, "invalid input")
    if values["partner_offers"] not in ("yes", "no"):
        return problem(422, "invalid partner_offers")
    person["partner_offers"] = values["partner_offers"]
    logger.info("preference_set id=%s", person["id"])
    return {"partner_offers": person["partner_offers"]}


@app.delete("/me/partner-offers")
async def remove_preference(request: Request):
    person = current(request)
    if is_problem(person):
        return person
    person["partner_offers"] = None
    logger.info("preference_removed id=%s", person["id"])
    return {"deleted": True}


@app.post("/me/bookings")
async def reserve(request: Request):
    person = current(request)
    if is_problem(person):
        return person
    values = await payload(request)
    if not valid_strings(values, ("slot",)):
        return problem(400, "invalid input")
    slot = values["slot"]
    previous = reservations.setdefault(person["id"], {})
    if slot in previous:
        return problem(409, "slot already booked")
    booking_id = next(reservation_numbers)
    previous[slot] = booking_id
    send_email(
        person["confirmation_email"],
        "Booking confirmed",
        f"Your booking is confirmed for {slot}",
    )
    logger.info("reservation id=%s", booking_id)
    return {"booking_id": booking_id, "slot": slot}


@app.post("/admin/offer-run")
async def promote(request: Request):
    values = await payload(request)
    if not valid_strings(values, ("campaign",)):
        return problem(400, "invalid input")
    totals = {"sent": 0, "shared": 0}
    for person in people.values():
        if person["partner_offers"] == "yes":
            send_sms(person["offers_phone"], values["campaign"])
            totals["sent"] += 1
            share_with_partner(
                "introduction_partner",
                dict(
                    member_id=person["id"],
                    city=person["city"],
                    orientation=person["orientation"],
                ),
            )
            totals["shared"] += 1
    logger.info("promotion sent=%s shared=%s", totals["sent"], totals["shared"])
    return totals

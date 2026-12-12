import logging
import secrets

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

from integrations import send_email, send_sms, share_with_partner

app = FastAPI()
logger = logging.getLogger("app")
people_by_user = {}
bookings = {}
BLOOD_TYPES = ("A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-")


def failure(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def read_strings(request, mandatory, extra=()):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    if not isinstance(value, dict):
        return None
    for name in mandatory:
        if name not in value or not isinstance(value[name], str):
            return None
    for name in extra:
        if name in value and not isinstance(value[name], str):
            return None
    return value


def find_person(user_id):
    if not user_id:
        return None
    return people_by_user.get(user_id)


@app.post("/donors")
async def signup(request: Request, x_user_id: str | None = Header(None)):
    if not x_user_id:
        return failure(422, "missing user")
    value = await read_strings(
        request,
        ["donor_name", "blood_type", "date_of_birth", "email",
         "appointment_phone", "offers_phone"],
        ["partner_offers"],
    )
    if value is None:
        return failure(422, "invalid input")
    if value["blood_type"] not in BLOOD_TYPES:
        return failure(422, "invalid blood_type")
    if "partner_offers" in value and value["partner_offers"] not in ("yes", "no"):
        return failure(422, "invalid partner_offers")
    if x_user_id in people_by_user:
        return failure(409, "already signed up")
    identifier = secrets.token_hex(8)
    people_by_user[x_user_id] = {
        "id": identifier,
        "name": value["donor_name"],
        "type": value["blood_type"],
        "born": value["date_of_birth"],
        "email": value["email"],
        "appointment_phone": value["appointment_phone"],
        "offers_phone": value["offers_phone"],
        "choice": value.get("partner_offers", "unanswered"),
        "booking": None,
    }
    logger.info("signup completed for donor %s", identifier)
    return JSONResponse({"donor_id": identifier}, status_code=201)


@app.post("/me/appointments")
async def create_booking(request: Request, x_user_id: str | None = Header(None)):
    value = await read_strings(request, ["appointment_day", "location"])
    if value is None:
        return failure(422, "invalid input")
    person = find_person(x_user_id)
    if person is None:
        return failure(404, "not found")
    if person["booking"] is not None:
        return failure(409, "appointment already exists")
    identifier = secrets.token_hex(8)
    booking = {
        "appointment_id": identifier,
        "appointment_day": value["appointment_day"],
        "location": value["location"],
    }
    bookings[identifier] = (x_user_id, booking)
    person["booking"] = identifier
    send_email(
        person["email"],
        "Donation appointment confirmation",
        f'Your appointment is on {booking["appointment_day"]} at {booking["location"]}.',
    )
    logger.info("booking created %s", identifier)
    return JSONResponse({"appointment_id": identifier}, status_code=201)


@app.get("/me/appointments/{appointment_id}")
def booking_details(appointment_id: str, x_user_id: str | None = Header(None)):
    entry = bookings.get(appointment_id)
    if find_person(x_user_id) is None or entry is None or entry[0] != x_user_id:
        return failure(404, "not found")
    return entry[1].copy()


@app.get("/me/partner-offers")
def preference(x_user_id: str | None = Header(None)):
    person = find_person(x_user_id)
    if person is None:
        return failure(404, "not found")
    return {"partner_offers": person["choice"]}


@app.delete("/me/partner-offers")
def remove_preference(x_user_id: str | None = Header(None)):
    person = find_person(x_user_id)
    if person is None:
        return failure(404, "not found")
    person["choice"] = "no"
    logger.info("partner offers withdrawn for donor %s", person["id"])
    return Response(status_code=204)


@app.post("/admin/partner-offers/send")
async def promotion(request: Request):
    value = await read_strings(request, ["campaign_text"])
    if value is None:
        return failure(422, "invalid input")
    recipients = [p for p in people_by_user.values() if p["choice"] == "yes"]
    for person in recipients:
        send_sms(person["offers_phone"], value["campaign_text"])
        share_with_partner(
            "donor_offers",
            {"donor_name": person["name"], "offers_phone": person["offers_phone"]},
        )
    logger.info("promotion completed; sent=%s", len(recipients))
    return {"sent": len(recipients)}

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
people = {}
offers = []
next_intake = 1
next_consultation = 1


def reply(status, content):
    return JSONResponse(status_code=status, content=content)


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def caller(request):
    return request.headers.get("X-User-Id") or None


@app.post("/intakes")
async def create_intake(request: Request):
    global next_intake
    data = await object_body(request)
    user = caller(request)
    if (
        not user
        or data is None
        or any(
            type(data.get(field)) is not str
            for field in ("name", "email", "contact_phone", "case_details")
        )
        or ("partner_offers" in data and type(data["partner_offers"]) is not bool)
    ):
        return reply(400, {"error": "Invalid intake"})
    if user in people:
        return reply(409, {"error": "Intake already exists"})

    record_id = next_intake
    next_intake += 1
    people[user] = {
        "id": record_id,
        "name": data["name"],
        "email": data["email"],
        "contact_phone": data["contact_phone"],
        "case_details": data["case_details"],
        "partner_offers": data.get("partner_offers"),
    }
    log.info("intake_created id=%s", record_id)
    return reply(201, {"id": record_id})


@app.get("/me/preferences")
async def get_preferences(request: Request):
    person = people.get(caller(request))
    if person is None:
        return reply(404, {"error": "Not found"})
    return reply(200, {"partner_offers": person["partner_offers"]})


@app.put("/me/preferences")
async def set_preferences(request: Request):
    person = people.get(caller(request))
    if person is None:
        return reply(404, {"error": "Not found"})
    data = await object_body(request)
    if data is None or type(data.get("partner_offers")) is not bool:
        return reply(400, {"error": "Invalid preference"})
    person["partner_offers"] = data["partner_offers"]
    log.info("preferences_updated id=%s", person["id"])
    return reply(200, {"partner_offers": person["partner_offers"]})


@app.post("/me/consultations")
async def book_consultation(request: Request):
    global next_consultation
    person = people.get(caller(request))
    if person is None:
        return reply(404, {"error": "Not found"})
    data = await object_body(request)
    if data is None or type(data.get("format")) is not str:
        return reply(400, {"error": "Invalid consultation"})
    if data["format"] not in ("phone", "video"):
        return reply(400, {"error": "format must be one of: phone, video"})

    consultation_id = next_consultation
    next_consultation += 1
    integrations.send_email(
        person["email"],
        "Consultation receipt",
        f"Consultation {consultation_id} confirmed: {data['format']}",
    )
    # BUG: a count-only event is populated with the full intake context.
    integrations.track(
        "consultation_booked",
        {
            "consultation_id": consultation_id,
            "contact_phone": person["contact_phone"],
            "case_details": person["case_details"],
        },
    )
    log.info("consultation_booked id=%s", consultation_id)
    return reply(201, {"id": consultation_id, "format": data["format"]})


@app.post("/admin/offers")
async def save_offer(request: Request):
    data = await object_body(request)
    if data is None or any(
        type(data.get(field)) is not str for field in ("subject", "message")
    ):
        return reply(400, {"error": "Invalid offer"})

    offer_id = len(offers) + 1
    offers.append(
        {"id": offer_id, "subject": data["subject"], "message": data["message"]}
    )
    log.info("offer_saved id=%s", offer_id)
    return reply(201, {"id": offer_id})


@app.post("/admin/offers/send")
async def send_offer(request: Request):
    data = await object_body(request)
    if data is None:
        return reply(400, {"error": "Invalid request"})
    if not offers:
        return reply(409, {"error": "No offer available"})

    offer = offers[-1]
    sent = 0
    for person in people.values():
        if person["partner_offers"] is True:
            integrations.send_email(
                person["email"], offer["subject"], offer["message"]
            )
            sent += 1
    log.info("offer_sent id=%s count=%s", offer["id"], sent)
    return reply(200, {"sent": sent, "offer_id": offer["id"]})

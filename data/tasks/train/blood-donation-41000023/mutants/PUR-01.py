import logging
from itertools import count

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

import integrations

app = FastAPI()
log = logging.getLogger("app")
donors = {}
appointments = {}
numbers = count(1)
TYPES = {"A+", "A-", "B+", "B-", "AB+", "AB-", "O+", "O-"}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def fields(request, required, optional=()):
    try:
        body = await request.json()
    except Exception:
        return None
    if not isinstance(body, dict):
        return None
    if any(k not in body or type(body[k]) is not str for k in required):
        return None
    if any(k in body and type(body[k]) is not str for k in optional):
        return None
    return body


def owner(user_id):
    return donors.get(user_id) if user_id else None


@app.post("/donors")
async def create_donor(request: Request, x_user_id: str | None = Header(default=None)):
    if not x_user_id:
        return error(422, "missing user")
    body = await fields(
        request,
        ("donor_name", "blood_type", "date_of_birth", "email",
         "appointment_phone", "offers_phone"),
        ("partner_offers",),
    )
    if body is None:
        return error(422, "invalid input")
    if body["blood_type"] not in TYPES:
        return error(422, "invalid blood_type")
    if body.get("partner_offers", "no") not in ("yes", "no"):
        return error(422, "invalid partner_offers")
    if x_user_id in donors:
        return error(409, "already signed up")
    donor_id = str(next(numbers))
    donors[x_user_id] = {
        "donor_id": donor_id,
        **{key: body[key] for key in (
            "donor_name", "blood_type", "date_of_birth", "email",
            "appointment_phone", "offers_phone"
        )},
        "partner_offers": body.get("partner_offers", "unanswered"),
        "appointment_id": None,
    }
    log.info("donor created %s", donor_id)
    return JSONResponse(status_code=201, content={"donor_id": donor_id})


@app.post("/me/appointments")
async def book(request: Request, x_user_id: str | None = Header(default=None)):
    body = await fields(request, ("appointment_day", "location"))
    if body is None:
        return error(422, "invalid input")
    donor = owner(x_user_id)
    if donor is None:
        return error(404, "not found")
    if donor["appointment_id"] is not None:
        return error(409, "appointment already exists")
    appointment_id = str(next(numbers))
    appointments[appointment_id] = {
        "appointment_id": appointment_id,
        "appointment_day": body["appointment_day"],
        "location": body["location"],
        "owner": x_user_id,
    }
    donor["appointment_id"] = appointment_id
    integrations.send_email(
        donor["email"],
        "Donation appointment confirmation",
        f'Your appointment is on {body["appointment_day"]} at {body["location"]}.',
    )
    log.info("appointment created %s", appointment_id)
    return JSONResponse(status_code=201, content={"appointment_id": appointment_id})


@app.get("/me/appointments/{appointment_id}")
def get_appointment(appointment_id: str, x_user_id: str | None = Header(default=None)):
    record = appointments.get(appointment_id)
    if not owner(x_user_id) or record is None or record["owner"] != x_user_id:
        return error(404, "not found")
    return {key: record[key] for key in ("appointment_id", "appointment_day", "location")}


@app.get("/me/partner-offers")
def get_choice(x_user_id: str | None = Header(default=None)):
    donor = owner(x_user_id)
    if donor is None:
        return error(404, "not found")
    return {"partner_offers": donor["partner_offers"]}


@app.delete("/me/partner-offers")
def withdraw(x_user_id: str | None = Header(default=None)):
    donor = owner(x_user_id)
    if donor is None:
        return error(404, "not found")
    donor["partner_offers"] = "no"
    log.info("partner offers withdrawn for donor %s", donor["donor_id"])
    return Response(status_code=204)


@app.post("/admin/partner-offers/send")
async def send_offers(request: Request):
    body = await fields(request, ("campaign_text",))
    if body is None:
        return error(422, "invalid input")
    sent = 0
    for donor in donors.values():
        if donor["partner_offers"] != "yes":
            continue
        integrations.send_sms(donor["offers_phone"], body["campaign_text"])
        # The partner accidentally receives the entire signup profile.
        integrations.share_with_partner(
            "donor_offers",
            {key: donor[key] for key in (
                "donor_name", "offers_phone", "blood_type", "date_of_birth",
                "appointment_phone", "email"
            )},
        )
        sent += 1
    log.info("partner offers run completed; sent=%s", sent)
    return {"sent": sent}

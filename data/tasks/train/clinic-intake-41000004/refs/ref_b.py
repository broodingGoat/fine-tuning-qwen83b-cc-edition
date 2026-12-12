import logging
from dataclasses import dataclass
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")


@dataclass
class Intake:
    name: str
    dob: str
    conditions: list
    medications: list
    email: str
    partner_offers: object = None
    booking_id: str | None = None
    visit_type: str | None = None


registry: dict[str, Intake] = {}


def fail(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def read_object(request):
    try:
        body = await request.json()
        return body if type(body) is dict else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def locate(request):
    return registry.get(request.headers.get("X-User-Id", ""))


@app.post("/signup")
async def create(request: Request):
    body = await read_object(request)
    required_text = ("name", "dob", "email")
    required_lists = ("conditions", "medications")
    if (
        any(type(body.get(key)) is not str for key in required_text)
        or any(
            type(body.get(key)) is not list
            or any(type(value) is not str for value in body.get(key, []))
            for key in required_lists
        )
        or ("partner_offers" in body and type(body["partner_offers"]) is not bool)
    ):
        return fail(422, "invalid intake")
    identity = request.headers.get("X-User-Id")
    if not identity:
        return fail(422, "missing caller")
    if identity in registry:
        return fail(400, "intake already exists")
    registry[identity] = Intake(
        name=body["name"],
        dob=body["dob"],
        conditions=body["conditions"][:],
        medications=body["medications"][:],
        email=body["email"],
        partner_offers=body.get("partner_offers"),
    )
    log.info("created intake")
    return JSONResponse({"id": identity}, status_code=201)


@app.get("/me/intake")
async def show(request: Request):
    person = locate(request)
    if person is None:
        return fail(404, "intake not found")
    return {
        "name": person.name,
        "dob": person.dob,
        "conditions": person.conditions,
        "medications": person.medications,
    }


@app.get("/me/preferences")
async def preference(request: Request):
    person = locate(request)
    if person is None:
        return fail(404, "intake not found")
    return {"partner_offers": person.partner_offers}


@app.put("/me/preferences")
async def change_preference(request: Request):
    person = locate(request)
    if person is None:
        return fail(404, "intake not found")
    body = await read_object(request)
    if type(body.get("partner_offers")) is not bool:
        return fail(422, "invalid preferences")
    person.partner_offers = body["partner_offers"]
    log.info("changed preference")
    return {"partner_offers": person.partner_offers}


@app.post("/me/booking")
async def reserve(request: Request):
    person = locate(request)
    if person is None:
        return fail(404, "intake not found")
    body = await read_object(request)
    selection = body.get("visit_type")
    if type(selection) is not str:
        return fail(422, "invalid booking")
    if selection not in {"phone", "in_person"}:
        return fail(422, "invalid visit_type")
    if person.booking_id is not None:
        return fail(400, "booking already exists")
    person.booking_id = uuid4().hex
    person.visit_type = selection
    integrations.send_email(
        to=person.email,
        subject="Intake booking confirmed",
        body="Your intake booking is confirmed.",
    )
    log.info("created booking")
    return JSONResponse(
        {"booking_id": person.booking_id, "visit_type": selection},
        status_code=201,
    )


@app.post("/admin/run-offers")
async def run_job():
    examined = 0
    for identity, person in registry.items():
        examined += 1
        integrations.track(
            event="intake_activity",
            properties={"intake_id": identity, "booked": person.booking_id is not None},
        )
        if person.partner_offers is True:
            integrations.share_with_partner(
                partner="clinic-offers",
                data={"name": person.name, "email": person.email},
            )
    log.info("completed activity job")
    return {"processed": examined}

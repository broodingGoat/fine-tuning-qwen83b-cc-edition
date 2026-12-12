import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
people = {}
refills = {}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def object_body(request):
    try:
        data = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def valid(data, required, optional=None):
    if data is None:
        return False
    for key, kind in required.items():
        if key not in data or type(data[key]) is not kind:
            return False
    for key, kind in (optional or {}).items():
        if key in data and type(data[key]) is not kind:
            return False
    return True


def current_user(header):
    if header is None:
        return None
    try:
        return people.get(int(header))
    except ValueError:
        return None


@app.post("/signup", status_code=201)
async def signup(request: Request):
    data = await object_body(request)
    if not valid(
        data,
        {"name": str, "dob": str, "email": str, "callback_phone": str},
        {"partner_offers": bool},
    ):
        return error(422, "invalid input")
    person_id = len(people) + 1
    people[person_id] = {
        "id": person_id,
        "name": data["name"],
        "dob": data["dob"],
        "email": data["email"],
        "callback_phone": data["callback_phone"],
        "partner_offers": data.get("partner_offers"),
    }
    log.info("signup %s", person_id)
    return {"id": person_id}


@app.put("/me/preferences")
async def preferences(request: Request, x_user_id: str | None = Header(None)):
    person = current_user(x_user_id)
    if person is None:
        return error(404, "not found")
    data = await object_body(request)
    if not valid(data, {"partner_offers": bool}):
        return error(422, "invalid input")
    person["partner_offers"] = data["partner_offers"]
    log.info("preferences updated %s", person["id"])
    return {"partner_offers": person["partner_offers"]}


@app.post("/me/refills", status_code=201)
async def create_refill(request: Request, x_user_id: str | None = Header(None)):
    person = current_user(x_user_id)
    if person is None:
        return error(404, "not found")
    data = await object_body(request)
    if not valid(data, {"drug": str, "prescriber": str, "fulfillment": str}):
        return error(422, "invalid input")
    if data["fulfillment"] not in ("pickup", "delivery"):
        return error(400, "fulfillment must be one of: pickup, delivery")
    refill_id = len(refills) + 1
    refills[refill_id] = {
        "id": refill_id,
        "owner": person["id"],
        "drug": data["drug"],
        "prescriber": data["prescriber"],
        "fulfillment": data["fulfillment"],
        "status": "pending",
    }
    log.info("refill created %s", refill_id)
    return {"id": refill_id, "status": "pending"}


@app.post("/me/refills/{id}/confirm")
async def confirm(id: int, request: Request, x_user_id: str | None = Header(None)):
    person = current_user(x_user_id)
    record = refills.get(id)
    if person is None or record is None or record["owner"] != person["id"]:
        return error(404, "not found")
    if await object_body(request) is None:
        return error(422, "invalid input")
    if record["status"] != "pending":
        return error(400, "request already confirmed")
    record["status"] = "confirmed"
    integrations.send_email(
        to=person["email"],
        subject="Refill status update",
        body="Your refill request is confirmed.",
    )
    log.info("refill confirmed %s", id)
    return {"id": id, "status": "confirmed"}


@app.post("/admin/partner-contacts")
async def partner_contacts(request: Request):
    if await object_body(request) is None:
        return error(422, "invalid input")
    contacts = [
        {
            "name": p["name"],
            "email": p["email"],
            "callback_phone": p["callback_phone"],
        }
        for p in people.values()
        if p["partner_offers"] is True
    ]
    if contacts:
        integrations.share_with_partner("refill-outreach", contacts)
    log.info("partner contact run count=%s", len(contacts))
    return {"shared": len(contacts)}

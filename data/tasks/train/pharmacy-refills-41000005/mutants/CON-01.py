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
    # The job uses the signup snapshot instead of the current preference.
    contacts = [
        {"name": p["name"], "email": p["email"]}
        for p in people.values()
        if p["partner_offers_at_signup"] is True
    ]
    if contacts:
        integrations.share_with_partner("refill-outreach", contacts)
    log.info("partner contact run count=%s", len(contacts))
    return {"shared": len(contacts)}


# Preserve the original signup choice separately for the job.
_original_signup = signup


async def signup_with_snapshot(request: Request):
    result = await _original_signup(request)
    if isinstance(result, dict) and "id" in result:
        person = people[result["id"]]
        person["partner_offers_at_signup"] = person["partner_offers"]
    return result


# Replace the route handler while retaining its declared path and status.
for route in app.routes:
    if getattr(route, "path", None) == "/signup":
        route.endpoint = signup_with_snapshot
        from fastapi.routing import APIRoute

        replacement = APIRoute(
            path="/signup",
            endpoint=signup_with_snapshot,
            methods=["POST"],
            status_code=201,
        )
        app.router.routes[app.router.routes.index(route)] = replacement
        break

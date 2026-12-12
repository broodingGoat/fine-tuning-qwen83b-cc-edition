import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
people = {}
next_id = 1


def reply(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request, required, optional=()):
    try:
        data = await request.json()
    except Exception:
        return None
    if not isinstance(data, dict):
        return None
    for key, kind in required.items():
        if key not in data or type(data[key]) is not kind:
            return None
    for key, kind in optional:
        if key in data and type(data[key]) is not kind:
            return None
    return data


def identity(request):
    value = request.headers.get("X-User-Id")
    return value if value else None


@app.post("/signup")
async def signup(request: Request):
    global next_id
    user = identity(request)
    data = await body(
        request,
        {
            "name": str, "email": str, "mobile_phone": str,
            "household_size": int, "income": int, "address": str,
        },
        (("sms_promotions", bool),),
    )
    if user is None or data is None:
        return reply(400, "Invalid input")
    if user in people:
        return reply(409, "Already signed up")
    record_id = str(next_id)
    next_id += 1
    people[user] = {
        "id": record_id,
        **{key: data[key] for key in (
            "name", "email", "mobile_phone", "household_size", "income", "address"
        )},
        "sms_promotions": data.get("sms_promotions"),
        "pickup": None,
    }
    log.info("signup created")
    return {"id": record_id}


@app.post("/me/pickups")
async def pickup(request: Request):
    user = identity(request)
    data = await body(request, {"slot": str})
    if user is None or data is None:
        return reply(400, "Invalid input")
    if data["slot"] not in ("morning", "afternoon"):
        return reply(400, "slot must be one of: morning, afternoon")
    person = people.get(user)
    if person is None:
        return reply(404, "Client not found")
    if person["pickup"] is not None:
        return reply(409, "Pickup already confirmed")
    slot = data["slot"]
    person["pickup"] = slot
    integrations.send_email(
        person["email"], "Pickup confirmed", f"Your {slot} pickup is confirmed."
    )
    log.info("pickup confirmed")
    return {"confirmed": True, "slot": slot}


@app.patch("/me")
async def update_choice(request: Request):
    user = identity(request)
    data = await body(request, {"sms_promotions": bool})
    if user is None or data is None:
        return reply(400, "Invalid input")
    person = people.get(user)
    if person is None:
        return reply(404, "Client not found")
    person["sms_promotions"] = data["sms_promotions"]
    log.info("promotion choice changed")
    return {"sms_promotions": person["sms_promotions"]}


@app.post("/admin/promotions")
async def promotions(request: Request):
    data = await body(request, {"message": str})
    if data is None:
        return reply(400, "Invalid input")
    sent = 0
    for person in people.values():
        if person["sms_promotions"] is True:
            # Reuses the household address as campaign-message context.
            text = f'{data["message"]} Address on file: {person["address"]}'
            integrations.send_sms(person["mobile_phone"], text)
            sent += 1
    log.info("promotion run completed")
    return {"sent": sent}

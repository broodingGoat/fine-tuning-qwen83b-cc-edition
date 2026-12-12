import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
registry = {}
counter = [0]


def error(code, text):
    return JSONResponse({"error": text}, status_code=code)


async def fields(request, schema, optional=None):
    try:
        payload = await request.json()
    except Exception:
        return None
    if not isinstance(payload, dict):
        return None
    if any(k not in payload or type(payload[k]) is not t for k, t in schema.items()):
        return None
    if optional and any(
        k in payload and type(payload[k]) is not t for k, t in optional.items()
    ):
        return None
    return payload


def caller(request):
    return request.headers.get("X-User-Id") or None


@app.post("/signup")
async def create(request: Request):
    payload = await fields(
        request,
        dict(name=str, email=str, mobile_phone=str, household_size=int,
             income=int, address=str),
        {"sms_promotions": bool},
    )
    uid = caller(request)
    if not uid or payload is None:
        return error(400, "Invalid input")
    if uid in registry:
        return error(409, "Already signed up")
    counter[0] += 1
    identifier = str(counter[0])
    registry[uid] = {
        "id": identifier,
        "contact": {
            "name": payload["name"],
            "email": payload["email"],
            "mobile_phone": payload["mobile_phone"],
            "address": payload["address"],
        },
        "household": (payload["household_size"], payload["income"]),
        "choice": payload.get("sms_promotions", None),
        "slot": None,
    }
    logger.info("new client registered")
    return {"id": identifier}


@app.patch("/me")
async def choice(request: Request):
    payload = await fields(request, {"sms_promotions": bool})
    uid = caller(request)
    if not uid or payload is None:
        return error(400, "Invalid input")
    if uid not in registry:
        return error(404, "Client not found")
    registry[uid]["choice"] = payload["sms_promotions"]
    logger.info("client choice updated")
    return {"sms_promotions": payload["sms_promotions"]}


@app.post("/me/pickups")
async def confirm(request: Request):
    payload = await fields(request, {"slot": str})
    uid = caller(request)
    if not uid or payload is None:
        return error(400, "Invalid input")
    slot = payload["slot"]
    if slot not in ("morning", "afternoon"):
        return error(400, "slot must be one of: morning, afternoon")
    record = registry.get(uid)
    if record is None:
        return error(404, "Client not found")
    if record["slot"] is not None:
        return error(409, "Pickup already confirmed")
    record["slot"] = slot
    integrations.send_email(
        record["contact"]["email"],
        "Pickup confirmed",
        "Your " + slot + " pickup is confirmed.",
    )
    logger.info("client pickup confirmed")
    return {"confirmed": True, "slot": slot}


@app.post("/admin/promotions")
async def send_campaign(request: Request):
    payload = await fields(request, {"message": str})
    if payload is None:
        return error(400, "Invalid input")
    recipients = [r for r in registry.values() if r["choice"] is True]
    for record in recipients:
        integrations.send_sms(record["contact"]["mobile_phone"], payload["message"])
    logger.info("promotional messages sent")
    return {"sent": len(recipients)}

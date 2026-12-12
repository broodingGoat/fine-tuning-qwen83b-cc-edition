import logging
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
numbers = count(1)

FIELDS = {
    "holder_name": str, "email": str, "service_phone": str,
    "street_address": str, "city": str, "meter_number": str,
    "meter_type": str, "usage_kwh": int,
}


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def body_object(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except Exception:
        return None


def valid(value, expected):
    return type(value) is expected


def owner(request):
    return request.headers.get("X-User-Id")


def my_record(request):
    return records.get(owner(request))


@app.post("/signup")
async def signup(request: Request):
    body = await body_object(request)
    if body is None or any(k not in body or not valid(body[k], t) for k, t in FIELDS.items()):
        return error(400, "Invalid signup fields")
    if "share_partner" in body and not valid(body["share_partner"], bool):
        return error(400, "Invalid share_partner")
    if body["meter_type"] not in ("water", "electric"):
        return error(400, "meter_type must be one of: water, electric")
    if not owner(request):
        return error(400, "Missing caller")
    if owner(request) in records:
        return error(400, "Account already exists")
    entry = {k: body[k] for k in FIELDS}
    entry.update(id=next(numbers), share_partner=body.get("share_partner", False),
                 confirmed=False)
    records[owner(request)] = entry
    log.info("account created id=%s", entry["id"])
    return JSONResponse(status_code=201, content={"id": entry["id"]})


@app.post("/me/confirm")
async def confirm(request: Request):
    entry = my_record(request)
    if entry is None:
        return error(404, "Account not found")
    body = await body_object(request)
    if body is None or not valid(body.get("reading_kwh"), int):
        return error(400, "Invalid reading_kwh")
    if entry["confirmed"]:
        return error(400, "Reading already confirmed")
    entry["confirmed"] = True
    integrations.send_email(entry["email"], "Reading confirmed", "Your reading was confirmed.")
    log.info("reading confirmed id=%s", entry["id"])
    return {"status": "confirmed"}


@app.patch("/me")
async def change_choice(request: Request):
    entry = my_record(request)
    if entry is None:
        return error(404, "Account not found")
    body = await body_object(request)
    if body is None or not valid(body.get("share_partner"), bool):
        return error(400, "Invalid share_partner")
    entry["share_partner"] = body["share_partner"]
    log.info("choice updated id=%s", entry["id"])
    return {"share_partner": entry["share_partner"]}


@app.post("/admin/offers-run")
async def offers_run(request: Request):
    body = await body_object(request)
    if body is None or not valid(body.get("cycle"), str):
        return error(400, "Invalid cycle")
    recorded = shared = 0
    for entry in records.values():
        if not entry["share_partner"]:
            continue
        integrations.track("offers_run", {"id": entry["id"], "usage_kwh": entry["usage_kwh"]})
        recorded += 1
        integrations.share_with_partner(
            "energy_savings", {"holder_name": entry["holder_name"], "city": entry["city"]}
        )
        shared += 1
    log.info("offers run recorded=%s shared=%s", recorded, shared)
    return {"recorded": recorded, "shared": shared}

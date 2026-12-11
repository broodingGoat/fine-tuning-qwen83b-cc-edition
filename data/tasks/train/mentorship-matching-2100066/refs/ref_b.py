import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

import integrations


app = FastAPI()
logger = logging.getLogger("app")


class Memory:
    def __init__(self):
        self.next_id = 1
        self.by_id = {}
        self.offer_choices = {}

    def add(self, user, values):
        key = self.next_id
        self.next_id += 1
        self.by_id[key] = (user, dict(values))
        return key

    def visible(self, key, user):
        item = self.by_id.get(key)
        if item is None or item[0] != user:
            return None
        return {"id": key, **item[1]}

    def remove_user(self, user):
        self.by_id = {key: item for key, item in self.by_id.items()
                      if item[0] != user}
        self.offer_choices.pop(user, None)


db = Memory()
profile_keys = ("name", "career_goals", "email", "reminder_phone", "availability")


def fail(status, text):
    return JSONResponse(status_code=status, content={"error": text})


async def parse(request, required):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    if any(type(value.get(key)) is not kind for key, kind in required.items()):
        return None
    return value


def identify(request):
    return request.headers.get("X-User-Id") or ""


@app.post("/me/profiles")
async def create(request: Request):
    user = identify(request)
    if not user:
        return fail(400, "X-User-Id required")
    data = await parse(request, dict.fromkeys(profile_keys, str))
    if data is None:
        return fail(400, "invalid profile")
    if data["availability"] not in {"open", "paused"}:
        return fail(400, "availability must be one of: open, paused")
    key = db.add(user, {field: data[field] for field in profile_keys})
    logger.info("created profile %d", key)
    return JSONResponse(status_code=201, content={"id": key})


@app.get("/me/profiles")
async def index(request: Request):
    user = identify(request)
    if not user:
        return fail(400, "X-User-Id required")
    return {"profiles": [db.visible(key, user) for key, item in db.by_id.items()
                         if item[0] == user]}


@app.get("/me/profiles/{profile_id}")
async def show(profile_id: int, request: Request):
    user = identify(request)
    if not user:
        return fail(400, "X-User-Id required")
    result = db.visible(profile_id, user)
    return result if result is not None else fail(404, "profile not found")


@app.put("/me/preferences")
async def preference(request: Request):
    user = identify(request)
    if not user:
        return fail(400, "X-User-Id required")
    data = await parse(request, {"partner_offers": bool})
    if data is None:
        return fail(400, "invalid partner_offers")
    db.offer_choices[user] = data["partner_offers"]
    logger.info("updated partner preference")
    return {"partner_offers": data["partner_offers"]}


@app.delete("/me/account")
async def remove(request: Request):
    user = identify(request)
    if not user:
        return fail(400, "X-User-Id required")
    db.remove_user(user)
    logger.info("removed account")
    return Response(status_code=204)


@app.post("/admin/profiles/{profile_id}/scheduling-alert")
async def alert(profile_id: int, request: Request):
    data = await parse(request, {"slot": str})
    if data is None:
        return fail(400, "invalid slot")
    item = db.by_id.get(profile_id)
    if item is None:
        return fail(404, "profile not found")
    profile = item[1]
    if profile["availability"] != "open":
        return fail(409, "availability is paused")
    integrations.send_sms(profile["reminder_phone"], f"Mentor scheduling: {data['slot']}")
    logger.info("queued scheduling alert %d", profile_id)
    return {"queued": True}


@app.post("/admin/partner-offers")
async def campaign(request: Request):
    data = await parse(request, {"campaign": str})
    if data is None:
        return fail(400, "invalid campaign")
    count = 0
    for owner, profile in db.by_id.values():
        if db.offer_choices.get(owner) is not True:
            continue
        payload = {key: profile[key] for key in ("name", "career_goals", "email")}
        payload["campaign"] = data["campaign"]
        integrations.share_with_partner("career_network", payload)
        count += 1
    logger.info("completed partner campaign count=%d", count)
    return {"sent": count}

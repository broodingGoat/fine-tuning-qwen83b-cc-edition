import itertools
import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

import integrations


app = FastAPI()
log = logging.getLogger("app")
profiles = {}
preferences = {}
numbers = itertools.count(1)
fields = ("name", "career_goals", "email", "reminder_phone", "availability")


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


def caller(request):
    return request.headers.get("X-User-Id") or None


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def owned(profile_id, user):
    record = profiles.get(profile_id)
    return record if record is not None and record["owner"] == user else None


def display(profile):
    return {"id": profile["id"], **{key: profile[key] for key in fields}}


@app.post("/me/profiles")
async def create_profile(request: Request):
    user = caller(request)
    if not user:
        return error(400, "X-User-Id required")
    body = await object_body(request)
    if body is None or any(type(body.get(key)) is not str for key in fields):
        return error(400, "invalid profile")
    if body["availability"] not in ("open", "paused"):
        return error(400, "availability must be one of: open, paused")
    profile_id = next(numbers)
    profiles[profile_id] = {
        "id": profile_id, "owner": user,
        **{key: body[key] for key in fields},
    }
    log.info("profile created id=%d", profile_id)
    return JSONResponse({"id": profile_id}, status_code=201)


@app.get("/me/profiles")
async def list_profiles(request: Request):
    user = caller(request)
    if not user:
        return error(400, "X-User-Id required")
    return {"profiles": [display(p) for p in profiles.values() if p["owner"] == user]}


@app.get("/me/profiles/{profile_id}")
async def get_profile(profile_id: int, request: Request):
    user = caller(request)
    if not user:
        return error(400, "X-User-Id required")
    profile = owned(profile_id, user)
    if profile is None:
        return error(404, "profile not found")
    return display(profile)


@app.put("/me/preferences")
async def set_preference(request: Request):
    user = caller(request)
    if not user:
        return error(400, "X-User-Id required")
    body = await object_body(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return error(400, "invalid partner_offers")
    preferences[user] = body["partner_offers"]
    log.info("partner preference updated")
    return {"partner_offers": preferences[user]}


@app.delete("/me/account")
async def delete_account(request: Request):
    user = caller(request)
    if not user:
        return error(400, "X-User-Id required")
    for profile_id in [i for i, p in profiles.items() if p["owner"] == user]:
        del profiles[profile_id]
    preferences.pop(user, None)
    log.info("account removed")
    return Response(status_code=204)


@app.post("/admin/profiles/{profile_id}/scheduling-alert")
async def scheduling_alert(profile_id: int, request: Request):
    body = await object_body(request)
    if body is None or type(body.get("slot")) is not str:
        return error(400, "invalid slot")
    profile = profiles.get(profile_id)
    if profile is None:
        return error(404, "profile not found")
    if profile["availability"] == "paused":
        return error(409, "availability is paused")
    integrations.send_sms(profile["reminder_phone"], "Mentor scheduling: " + body["slot"])
    log.info("scheduling alert queued id=%d", profile_id)
    return {"queued": True}


@app.post("/admin/partner-offers")
async def partner_offers(request: Request):
    body = await object_body(request)
    if body is None or type(body.get("campaign")) is not str:
        return error(400, "invalid campaign")
    sent = 0
    for profile in profiles.values():
        # A cached positive choice is never invalidated by a later withdrawal;
        # accounts without a recorded choice are also included.
        if preferences.get(profile["owner"], True) is not False or profile.get("_ever_yes"):
            integrations.share_with_partner("career_network", {
                "campaign": body["campaign"],
                "name": profile["name"],
                "career_goals": profile["career_goals"],
                "email": profile["email"],
            })
            sent += 1
    log.info("partner campaign completed count=%d", sent)
    return {"sent": sent}

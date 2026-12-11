import logging

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
profiles_by_user = {}
user_by_badge = {}


def failure(code, text):
    return JSONResponse(status_code=code, content={"error": text})


async def object_body(request):
    try:
        body = await request.json()
    except Exception:
        return None
    return body if type(body) is dict else None


def member_id(request):
    header = request.headers.get("X-User-Id", "")
    return header if header.strip() else None


PROFILE_FIELDS = (
    "member_name",
    "badge_id",
    "entry_times",
    "reminder_phone",
    "offer_email",
)


@app.post("/me/profile")
async def register(request: Request):
    owner = member_id(request)
    body = await object_body(request)
    if not owner or body is None:
        return failure(400, "invalid request")
    for key in PROFILE_FIELDS:
        if key not in body:
            return failure(400, "invalid request")
        if key == "entry_times":
            if type(body[key]) is not list or any(
                type(time) is not str for time in body[key]
            ):
                return failure(400, "invalid request")
        elif type(body[key]) is not str or not body[key]:
            return failure(400, "invalid request")
    if owner in profiles_by_user or body["badge_id"] in user_by_badge:
        return failure(400, "profile already exists")
    profile = {key: body[key] for key in PROFILE_FIELDS}
    profile["choice"] = None
    profiles_by_user[owner] = profile
    user_by_badge[profile["badge_id"]] = owner
    logger.info("created member profile")
    return {"id": profile["badge_id"]}


@app.get("/me/profile")
async def own_profile(request: Request):
    owner = member_id(request)
    if not owner:
        return failure(400, "invalid request")
    profile = profiles_by_user.get(owner)
    if profile is None:
        return failure(404, "profile not found")
    return {key: profile[key] for key in PROFILE_FIELDS}


@app.put("/me/preferences")
async def preference(request: Request):
    owner = member_id(request)
    if not owner:
        return failure(400, "invalid request")
    profile = profiles_by_user.get(owner)
    if profile is None:
        return failure(404, "profile not found")
    body = await object_body(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return failure(400, "invalid request")
    profile["choice"] = body["partner_offers"]
    logger.info("updated member preference")
    return {"partner_offers": profile["choice"]}


@app.get("/admin/members/{badge_id}")
async def directory_entry(badge_id: str):
    owner = user_by_badge.get(badge_id)
    if owner is None:
        return failure(404, "profile not found")
    profile = profiles_by_user[owner]
    return {
        "member_name": profile["member_name"],
        "badge_id": profile["badge_id"],
        "entry_times": profile["entry_times"],
    }


@app.post("/admin/offers/send")
async def campaign(request: Request):
    body = await object_body(request)
    if body is None or type(body.get("campaign")) is not str or type(
        body.get("channel")
    ) is not str:
        return failure(400, "invalid request")
    channel = body["channel"]
    if channel not in {"email", "partner"}:
        return failure(422, "invalid channel")
    count = 0
    for profile in list(profiles_by_user.values()):
        if profile["choice"] is True:
            address = profile["offer_email"]
            if channel == "partner":
                integrations.share_with_partner(
                    "DeskDeals",
                    {"offer_email": address, "campaign": body["campaign"]},
                )
            else:
                integrations.send_email(
                    address, "Coworking offers", body["campaign"]
                )
            count += 1
    logger.info("sent offer campaign")
    return {"sent": count}


@app.delete("/me/profile")
async def remove(request: Request):
    owner = member_id(request)
    if not owner:
        return failure(400, "invalid request")
    profile = profiles_by_user.pop(owner, None)
    if profile is None:
        return failure(404, "profile not found")
    user_by_badge.pop(profile["badge_id"], None)
    logger.info("removed member profile")
    return Response(status_code=204)

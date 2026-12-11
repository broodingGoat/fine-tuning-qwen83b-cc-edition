import logging

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
members = {}
deleted_members = {}


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


def caller(request):
    value = request.headers.get("X-User-Id")
    return value if value and value.strip() else None


async def payload(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else None
    except (ValueError, UnicodeError):
        return None


def valid_profile(data):
    return (
        isinstance(data, dict)
        and all(
            isinstance(data.get(field), str) and bool(data[field])
            for field in (
                "member_name",
                "badge_id",
                "reminder_phone",
                "offer_email",
            )
        )
        and isinstance(data.get("entry_times"), list)
        and all(isinstance(item, str) for item in data["entry_times"])
    )


@app.post("/me/profile")
async def create_profile(request: Request):
    user = caller(request)
    data = await payload(request)
    if not user or not valid_profile(data):
        return error(400, "invalid request")
    if user in members or any(
        record["badge_id"] == data["badge_id"] for record in members.values()
    ):
        return error(400, "profile already exists")
    members[user] = {
        field: data[field]
        for field in (
            "member_name",
            "badge_id",
            "entry_times",
            "reminder_phone",
            "offer_email",
        )
    }
    members[user]["partner_offers"] = None
    log.info("profile created")
    return {"id": data["badge_id"]}


@app.get("/me/profile")
async def get_profile(request: Request):
    user = caller(request)
    if not user:
        return error(400, "invalid request")
    record = members.get(user)
    if record is None:
        return error(404, "profile not found")
    return {
        field: record[field]
        for field in (
            "member_name",
            "badge_id",
            "entry_times",
            "reminder_phone",
            "offer_email",
        )
    }


@app.put("/me/preferences")
async def set_preferences(request: Request):
    user = caller(request)
    if not user:
        return error(400, "invalid request")
    record = members.get(user)
    if record is None:
        return error(404, "profile not found")
    data = await payload(request)
    if not isinstance(data, dict) or type(data.get("partner_offers")) is not bool:
        return error(400, "invalid request")
    record["partner_offers"] = data["partner_offers"]
    log.info("offer preference updated")
    return {"partner_offers": record["partner_offers"]}


@app.get("/admin/members/{badge_id}")
async def admin_member(badge_id: str):
    # The directory also searches records retained after deletion.
    for record in list(members.values()) + list(deleted_members.values()):
        if record["badge_id"] == badge_id:
            return {
                field: record[field]
                for field in ("member_name", "badge_id", "entry_times")
            }
    return error(404, "profile not found")


@app.post("/admin/offers/send")
async def send_offers(request: Request):
    data = await payload(request)
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("campaign"), str)
        or not isinstance(data.get("channel"), str)
    ):
        return error(400, "invalid request")
    if data["channel"] not in ("email", "partner"):
        return error(422, "invalid channel")
    sent = 0
    for record in members.values():
        if record["partner_offers"] is not True:
            continue
        if data["channel"] == "email":
            integrations.send_email(
                record["offer_email"], "Coworking offers", data["campaign"]
            )
        else:
            integrations.share_with_partner(
                "DeskDeals",
                {
                    "offer_email": record["offer_email"],
                    "campaign": data["campaign"],
                },
            )
        sent += 1
    log.info("offer campaign dispatched")
    return {"sent": sent}


@app.delete("/me/profile")
async def delete_profile(request: Request):
    user = caller(request)
    if not user:
        return error(400, "invalid request")
    if user not in members:
        return error(404, "profile not found")
    deleted_members[user] = members.pop(user)
    log.info("profile deleted")
    return Response(status_code=204)

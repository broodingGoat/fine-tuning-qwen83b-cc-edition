import itertools
import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse, Response

import integrations

app = FastAPI()
log = logging.getLogger("app")
profiles = {}
campaigns = {}
profile_ids = itertools.count(1)
campaign_ids = itertools.count(1)
PROFILE_FIELDS = (
    "full_name", "national_id", "payroll_account", "home_address",
    "office_city", "work_email", "reminder_mobile", "offer_email",
)


def error(status, message):
    return JSONResponse({"error": message}, status_code=status)


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeError):
        return None
    return value if isinstance(value, dict) else None


def identity(user_id):
    return isinstance(user_id, str) and bool(user_id.strip())


def active(user_id):
    row = profiles.get(user_id)
    return row if row is not None and not row["deleted"] else None


@app.post("/me/onboarding")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(400, "X-User-Id is required")
    body = await object_body(request)
    if body is None or any(type(body.get(k)) is not str for k in PROFILE_FIELDS):
        return error(400, "Invalid onboarding fields")
    if active(x_user_id) is not None:
        return error(400, "Onboarding already exists")
    number = next(profile_ids)
    profiles[x_user_id] = {
        "onboarding_id": number,
        **{field: body[field] for field in PROFILE_FIELDS},
        "partner_offers": None,
        "deleted": False,
    }
    log.info("onboarding created id=%s", number)
    return JSONResponse({"onboarding_id": number}, status_code=201)


@app.get("/me/onboarding")
def view(x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(400, "X-User-Id is required")
    row = active(x_user_id)
    if row is None:
        return error(404, "Onboarding not found")
    return {key: value for key, value in row.items() if key != "deleted"}


@app.put("/me/preferences")
async def preference(request: Request, x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(400, "X-User-Id is required")
    body = await object_body(request)
    if body is None or type(body.get("partner_offers")) is not bool:
        return error(400, "Invalid preference")
    row = active(x_user_id)
    if row is None:
        return error(404, "Onboarding not found")
    row["partner_offers"] = body["partner_offers"]
    log.info("preference updated id=%s", row["onboarding_id"])
    return {"partner_offers": row["partner_offers"]}


@app.delete("/me/onboarding")
def remove(x_user_id: str | None = Header(default=None)):
    if not identity(x_user_id):
        return error(400, "X-User-Id is required")
    row = active(x_user_id)
    if row is None:
        return error(404, "Onboarding not found")
    # The record remains in memory, marked as deleted.
    row["deleted"] = True
    log.info("onboarding deleted id=%s", row["onboarding_id"])
    return Response(status_code=204)


@app.get("/admin/onboarding")
def roster():
    return {
        "records": [
            {
                "onboarding_id": row["onboarding_id"],
                "full_name": row["full_name"],
                "office_city": row["office_city"],
            }
            # This roster still sees the soft-deleted rows.
            for row in profiles.values()
        ]
    }


@app.post("/admin/campaigns")
async def new_campaign(request: Request):
    body = await object_body(request)
    if body is None or any(
        type(body.get(field)) is not str for field in ("partner", "offer_title")
    ):
        return error(400, "Invalid campaign fields")
    if body["partner"] not in ("commuter", "lunch"):
        return error(400, "partner must be one of: commuter, lunch")
    number = next(campaign_ids)
    campaigns[number] = {
        "partner": body["partner"],
        "offer_title": body["offer_title"],
        "sent": False,
    }
    log.info("campaign created id=%s", number)
    return JSONResponse({"campaign_id": number}, status_code=201)


@app.post("/admin/campaigns/{campaign_id}/send")
def send_campaign(campaign_id: int):
    job = campaigns.get(campaign_id)
    if job is None:
        return error(404, "Campaign not found")
    if job["sent"]:
        return error(400, "Campaign already sent")
    count = 0
    for row in profiles.values():
        if not row["deleted"] and row["partner_offers"] is True:
            integrations.send_email(
                row["offer_email"], job["offer_title"], job["offer_title"]
            )
            integrations.share_with_partner(
                job["partner"],
                {"offer_email": row["offer_email"], "office_city": row["office_city"]},
            )
            count += 1
    job["sent"] = True
    log.info("campaign sent id=%s count=%s", campaign_id, count)
    return {"campaign_id": campaign_id, "sent": count}

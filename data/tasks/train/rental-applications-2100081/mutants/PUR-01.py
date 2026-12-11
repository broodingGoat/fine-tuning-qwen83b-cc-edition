import logging

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
applications = {}
preferences = {}
next_id = 1


def error(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def body(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else {}
    except (ValueError, UnicodeDecodeError):
        return {}


def identity(user):
    return None if isinstance(user, str) and user else error(422, "X-User-Id required")


def record(application_id, user):
    item = applications.get(application_id)
    if item is None or item["owner"] != user:
        return None
    return item


@app.post("/applications")
async def create(request: Request, x_user_id: str | None = Header(default=None)):
    global next_id
    if (failure := identity(x_user_id)) is not None:
        return failure
    data = await body(request)
    for key in ("name", "email", "reminder_phone"):
        if type(data.get(key)) is not str:
            return error(422, "Invalid application fields")
    if type(data.get("annual_income")) is not int:
        return error(422, "Invalid application fields")
    addresses = data.get("prior_addresses")
    if type(addresses) is not list or any(type(address) is not str for address in addresses):
        return error(422, "Invalid application fields")
    application_id = next_id
    next_id += 1
    applications[application_id] = {
        "id": application_id, "owner": x_user_id, "status": "draft",
        **{key: data[key] for key in
           ("name", "email", "reminder_phone", "annual_income", "prior_addresses")},
    }
    log.info("application created id=%s", application_id)
    return {"id": application_id}


@app.get("/applications/{application_id}")
async def get_application(application_id: int, x_user_id: str | None = Header(default=None)):
    if (failure := identity(x_user_id)) is not None:
        return failure
    item = record(application_id, x_user_id)
    if item is None:
        return error(404, "Application not found")
    log.info("application viewed id=%s", application_id)
    return {key: value for key, value in item.items() if key != "owner"}


@app.put("/applications/{application_id}/status")
async def set_status(application_id: int, request: Request,
                     x_user_id: str | None = Header(default=None)):
    if (failure := identity(x_user_id)) is not None:
        return failure
    item = record(application_id, x_user_id)
    if item is None:
        return error(404, "Application not found")
    data = await body(request)
    if type(data.get("status")) is not str:
        return error(422, "Invalid status")
    if data["status"] not in ("draft", "submitted"):
        return error(400, "status must be one of: draft, submitted")
    if item["status"] == "submitted":
        return error(409, "Application already submitted")
    item["status"] = data["status"]
    log.info("application status changed id=%s", application_id)
    return {"id": application_id, "status": item["status"]}


@app.put("/me/preferences")
async def set_preferences(request: Request, x_user_id: str | None = Header(default=None)):
    if (failure := identity(x_user_id)) is not None:
        return failure
    data = await body(request)
    if type(data.get("partner_offers")) is not bool:
        return error(422, "Invalid preference")
    preferences[x_user_id] = data["partner_offers"]
    log.info("offer preference updated")
    return {"partner_offers": preferences[x_user_id]}


@app.get("/me/preferences")
async def get_preferences(x_user_id: str | None = Header(default=None)):
    if (failure := identity(x_user_id)) is not None:
        return failure
    return {"partner_offers": preferences.get(x_user_id, False)}


@app.post("/admin/partner-offers")
async def partner_offers(request: Request):
    data = await body(request)
    if type(data.get("partner")) is not str:
        return error(422, "Invalid partner")
    sent = 0
    for item in applications.values():
        if item["status"] == "submitted" and preferences.get(item["owner"], False):
            integrations.share_with_partner(
                data["partner"],
                {key: value for key, value in item.items() if key != "owner"},
            )
            sent += 1
    log.info("partner offer job completed count=%s", sent)
    return {"sent": sent}

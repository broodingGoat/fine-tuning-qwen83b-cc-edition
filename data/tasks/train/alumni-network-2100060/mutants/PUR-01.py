import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
app.state.records = {}
app.state.next_id = 1
log = logging.getLogger("app")


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


def caller(request):
    return request.headers.get("X-User-Id") or None


async def body(request, fields):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(value, dict):
        return None
    for key, typ in fields.items():
        item = value.get(key)
        if typ is int:
            if type(item) is not int:
                return None
        elif type(item) is not typ:
            return None
    return value


def owned(profile_id, user):
    record = app.state.records.get(profile_id)
    if record is None or record["owner"] != user:
        return None
    return record


@app.post("/profiles")
async def add_profile(request: Request):
    user = caller(request)
    if user is None:
        return error(400, "missing caller")
    data = await body(request, {
        "name": str, "class_year": int, "employer": str,
        "reunion_contact_phone": str, "visibility": str,
    })
    if data is None:
        return error(400, "invalid input")
    if data["visibility"] not in ("listed", "unlisted"):
        return error(422, "invalid visibility")
    profile_id = app.state.next_id
    app.state.next_id += 1
    app.state.records[profile_id] = {
        "owner": user, "name": data["name"], "class_year": data["class_year"],
        "employer": data["employer"],
        "reunion_contact_phone": data["reunion_contact_phone"],
        "visibility": data["visibility"], "reminder_sent": False,
    }
    log.info("profile_created id=%s", profile_id)
    return {"id": profile_id}


@app.get("/profiles/{profile_id}")
async def get_profile(profile_id: int, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "missing caller")
    record = owned(profile_id, user)
    if record is None:
        return error(404, "profile not found")
    log.info("profile_viewed id=%s", profile_id)
    return {
        "id": profile_id, "name": record["name"],
        "class_year": record["class_year"], "employer": record["employer"],
        "visibility": record["visibility"],
    }


@app.put("/profiles/{profile_id}")
async def edit_profile(profile_id: int, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "missing caller")
    record = owned(profile_id, user)
    if record is None:
        return error(404, "profile not found")
    data = await body(request, {"employer": str, "visibility": str})
    if data is None:
        return error(400, "invalid input")
    if data["visibility"] not in ("listed", "unlisted"):
        return error(422, "invalid visibility")
    record["employer"] = data["employer"]
    record["visibility"] = data["visibility"]
    log.info("profile_updated id=%s", profile_id)
    return {
        "id": profile_id, "employer": record["employer"],
        "visibility": record["visibility"],
    }


@app.post("/profiles/{profile_id}/reminder")
async def send_reminder(profile_id: int, request: Request):
    user = caller(request)
    if user is None:
        return error(400, "missing caller")
    record = owned(profile_id, user)
    if record is None:
        return error(404, "profile not found")
    if record["reminder_sent"]:
        return error(409, "reminder already sent")
    integrations.send_sms(
        record["reunion_contact_phone"], "Your reunion reminder is ready."
    )
    integrations.track(
        "reunion_reminder_sent",
        {
            "profile_id": profile_id,
            "reunion_contact_phone": record["reunion_contact_phone"],
        },
    )
    record["reminder_sent"] = True
    log.info("reunion_reminder_sent id=%s", profile_id)
    return {"sent": True}

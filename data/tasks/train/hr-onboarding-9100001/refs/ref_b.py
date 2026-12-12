import logging
from datetime import date

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
events = logging.getLogger("app")
entries = {}
sequence = iter(range(1, 1000000))
allowed_groups = ("engineering", "operations")


class InputError(Exception):
    def __init__(self, status, message):
        self.status = status
        self.message = message


@app.exception_handler(InputError)
async def handle_input_error(request, exc):
    return JSONResponse({"error": exc.message}, status_code=exc.status)


async def object_body(request):
    try:
        body = await request.json()
    except (ValueError, UnicodeError):
        raise InputError(422, "invalid input")
    if not isinstance(body, dict):
        raise InputError(422, "invalid input")
    return body


def text(body, field):
    value = body.get(field)
    if not isinstance(value, str):
        raise InputError(422, "invalid input")
    return value


def iso_day(body, field):
    value = text(body, field)
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise InputError(422, "invalid date")
    if parsed.isoformat() != value:
        raise InputError(422, "invalid date")
    return value


def group(body):
    value = text(body, "employment_group")
    if value not in allowed_groups:
        raise InputError(422, "invalid employment_group")
    return value


def caller(request):
    user = request.headers.get("X-User-Id")
    if not user:
        raise InputError(422, "missing user id")
    return user


def owned(identifier, request):
    user = caller(request)
    entry = entries.get(identifier)
    if entry is None or entry["user"] != user:
        raise InputError(404, "not found")
    return entry


@app.post("/onboardings", status_code=201)
async def enroll(request: Request):
    user = caller(request)
    body = await object_body(request)
    name = text(body, "new_hire_name")
    number = text(body, "government_id_number")
    account = text(body, "payroll_account_number")
    address = text(body, "kit_delivery_address")
    day = iso_day(body, "start_day")
    employment_group = group(body)
    identifier = next(sequence)
    entries[identifier] = {
        "user": user, "new_hire_name": name, "government_id_number": number,
        "payroll_account_number": account, "kit_delivery_address": address,
        "start_day": day, "employment_group": employment_group,
        "delivery_status": "pending",
    }
    events.info("created onboarding %d", identifier)
    return {"id": identifier}


@app.get("/onboardings/{identifier}")
async def detail(identifier: int, request: Request):
    entry = owned(identifier, request)
    events.info("viewed onboarding %d", identifier)
    return {
        "id": identifier, "new_hire_name": entry["new_hire_name"],
        "start_day": entry["start_day"],
        "employment_group": entry["employment_group"],
        "delivery_status": entry["delivery_status"],
    }


@app.post("/onboardings/{identifier}/dispatch")
async def send_kit(identifier: int, request: Request):
    entry = owned(identifier, request)
    if entry["delivery_status"] != "pending":
        raise InputError(409, "already dispatched")
    body = entry["new_hire_name"] + " | " + entry["kit_delivery_address"]
    integrations.send_email("shipping@example.test", "Starter kit delivery", body)
    entry["delivery_status"] = "sent"
    events.info("dispatched kit for onboarding %d", identifier)
    return {"id": identifier, "delivery_status": "sent"}


@app.post("/admin/daily-summary")
async def dashboard(request: Request):
    body = await object_body(request)
    day = iso_day(body, "day")
    employment_group = group(body)
    count = len([
        entry for entry in entries.values()
        if entry["start_day"] == day
        and entry["employment_group"] == employment_group
    ])
    integrations.send_email(
        "dashboard@example.test", "Daily sign-ups",
        employment_group + " | " + str(count),
    )
    events.info("generated daily sign-up summary")
    return {"day": day, "employment_group": employment_group, "count": count}

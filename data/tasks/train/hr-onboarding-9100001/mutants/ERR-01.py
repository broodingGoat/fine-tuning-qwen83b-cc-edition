import logging
from datetime import date

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
log = logging.getLogger("app")
records = {}
next_id = 1
GROUPS = {"engineering", "operations"}


def fail(code, message):
    return JSONResponse(status_code=code, content={"error": message})


async def payload(request):
    try:
        value = await request.json()
        return value if isinstance(value, dict) else {}
    except (ValueError, UnicodeError):
        return {}


def valid_day(value):
    if not isinstance(value, str):
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def owner(request):
    value = request.headers.get("X-User-Id")
    return value if value else None


def lookup(record_id, request):
    record = records.get(record_id)
    if record is None or record["owner"] != owner(request):
        return None
    return record


@app.post("/onboardings")
async def create(request: Request):
    global next_id
    if not owner(request):
        return fail(422, "missing user id")
    data = await payload(request)
    fields = ("new_hire_name", "government_id_number",
              "payroll_account_number", "kit_delivery_address",
              "start_day", "employment_group")
    if any(not isinstance(data.get(key), str) for key in fields):
        return fail(422, "invalid input")
    if data["employment_group"] not in GROUPS:
        return fail(422, "invalid employment_group")
    if not valid_day(data["start_day"]):
        return fail(422, "invalid date")
    identifier = next_id
    next_id += 1
    records[identifier] = {key: data[key] for key in fields}
    records[identifier].update(owner=owner(request), delivery_status="pending")
    log.info("onboarding created id=%s", identifier)
    return JSONResponse(status_code=201, content={"id": identifier})


@app.get("/onboardings/{record_id}")
async def read(record_id: int, request: Request):
    if not owner(request):
        return fail(422, "missing user id")
    item = lookup(record_id, request)
    if item is None:
        return fail(404, "not found")
    log.info("onboarding read id=%s", record_id)
    return {"id": record_id, **{
        key: item[key] for key in
        ("new_hire_name", "start_day", "employment_group", "delivery_status")
    }}


@app.post("/onboardings/{record_id}/dispatch")
async def dispatch(record_id: int, request: Request):
    if not owner(request):
        return fail(422, "missing user id")
    item = lookup(record_id, request)
    if item is None:
        return fail(404, "not found")
    if item["delivery_status"] == "sent":
        return fail(409, "already dispatched")
    integrations.send_email(
        "shipping@example.test", "Starter kit delivery",
        item["new_hire_name"] + " | " + item["kit_delivery_address"],
    )
    item["delivery_status"] = "sent"
    log.info("kit dispatched id=%s", record_id)
    return {"id": record_id, "delivery_status": "sent"}


@app.post("/admin/daily-summary")
async def summary(request: Request):
    data = await payload(request)
    if not valid_day(data.get("day")):
        day = data.get("day")
        if isinstance(day, str):
            return fail(422, f"invalid date: {day}")
        return fail(422, "invalid date")
    if not isinstance(data.get("employment_group"), str):
        return fail(422, "invalid input")
    if data["employment_group"] not in GROUPS:
        return fail(422, "invalid employment_group")
    group, day = data["employment_group"], data["day"]
    count = sum(item["start_day"] == day and item["employment_group"] == group
                for item in records.values())
    integrations.send_email(
        "dashboard@example.test", "Daily sign-ups", f"{group} | {count}",
    )
    log.info("daily summary generated")
    return {"day": day, "employment_group": group, "count": count}

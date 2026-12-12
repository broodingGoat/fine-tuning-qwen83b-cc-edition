import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations


app = FastAPI()
log = logging.getLogger("app")
profiles = {}
next_id = 1
ORIENTATIONS = {"straight", "gay", "bisexual", "asexual", "queer"}


def error(status, message):
    return JSONResponse(status_code=status, content={"error": message})


async def body(request):
    try:
        value = await request.json()
    except (ValueError, TypeError):
        return None
    return value if isinstance(value, dict) else None


def member(request):
    return request.headers.get("X-User-Id")


def owned(record_id, request):
    row = profiles.get(record_id)
    if row is None or row["owner"] != member(request):
        return None
    return row


@app.post("/profiles")
async def add_profile(request: Request):
    owner = member(request)
    data = await body(request)
    if not owner or data is None:
        return error(422, "invalid request")
    if any(
        field not in data or not isinstance(data[field], str)
        for field in ("name", "location", "orientation", "reminder_phone")
    ):
        return error(422, "invalid fields")
    if type(data.get("age")) is not int:
        return error(422, "invalid age")
    if data["orientation"] not in ORIENTATIONS:
        return error(422, "invalid orientation")
    global next_id
    record_id = next_id
    next_id += 1
    profiles[record_id] = {
        "id": record_id,
        "owner": owner,
        "name": data["name"],
        "age": data["age"],
        "location": data["location"],
        "orientation": data["orientation"],
        "reminder_phone": data["reminder_phone"],
        "appointment_at": None,
    }
    log.info("profile created id=%s", record_id)
    return JSONResponse(status_code=201, content={"id": record_id})


@app.get("/profiles/{record_id}")
async def get_profile(record_id: int, request: Request):
    row = owned(record_id, request)
    if row is None:
        return error(404, "profile not found")
    log.info("profile viewed id=%s", record_id)
    return {
        field: row[field]
        for field in ("id", "name", "age", "location", "orientation")
    }


@app.post("/profiles/{record_id}/reminder")
async def book_reminder(record_id: int, request: Request):
    row = owned(record_id, request)
    if row is None:
        return error(404, "profile not found")
    data = await body(request)
    if data is None or not isinstance(data.get("appointment_at"), str):
        return error(422, "invalid appointment_at")
    if row["appointment_at"] is not None:
        return error(409, "appointment already booked")
    appointment_at = data["appointment_at"]
    integrations.send_sms(
        row["reminder_phone"], "Profile review reminder: " + appointment_at
    )
    row["appointment_at"] = appointment_at
    log.info("reminder booked id=%s", record_id)
    return {"id": record_id, "appointment_at": appointment_at}


@app.post("/admin/weekly-report")
async def weekly_report(request: Request):
    data = await body(request)
    if data is None or not isinstance(data.get("category"), str):
        return error(422, "invalid fields")
    category = data["category"]
    if category not in ORIENTATIONS:
        return error(422, "invalid category")
    count = sum(row["orientation"] == category for row in profiles.values())
    matching = [row for row in profiles.values() if row["orientation"] == category]
    properties = {"category": category, "count": count}
    if matching:
        properties["reminder_phone"] = matching[-1]["reminder_phone"]
    integrations.track("weekly_profile_report", properties)
    log.info("weekly report generated")
    return {"category": category, "count": count}

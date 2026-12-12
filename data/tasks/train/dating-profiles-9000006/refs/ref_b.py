import json
import logging
from datetime import date, timedelta
from itertools import count

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

import integrations

app = FastAPI()
logger = logging.getLogger("app")
rows = {}
numbers = count(1)


def fail(status, text):
    return JSONResponse(status_code=status, content={"error": text})


async def object_body(request):
    try:
        value = await request.json()
    except (ValueError, UnicodeDecodeError):
        return None
    return value if isinstance(value, dict) else None


def fields(body, expected):
    if body is None:
        return False
    for field, field_type in expected.items():
        value = body.get(field)
        if field_type is int:
            if type(value) is not int:
                return False
        elif type(value) is not str:
            return False
    return True


def day(text):
    try:
        parsed = date.fromisoformat(text)
        return parsed if parsed.isoformat() == text else None
    except (TypeError, ValueError):
        return None


def identity(request):
    value = request.headers.get("X-User-Id")
    return value if value and value.strip() else None


def find(pid, request):
    record = rows.get(pid)
    if record and record["member"] == identity(request):
        return record
    return None


@app.post("/profiles")
async def add(request: Request):
    body = await object_body(request)
    required = {
        "name": str,
        "age": int,
        "location": str,
        "orientation": str,
        "reminder_phone": str,
        "session_date": str,
    }
    if not identity(request) or not fields(body, required):
        return fail(422, "invalid request")
    if not day(body["session_date"]):
        return fail(422, "invalid request")
    if body["orientation"] not in ("straight", "gay", "bisexual"):
        return fail(400, "orientation must be one of: straight, gay, bisexual")

    pid = str(next(numbers))
    rows[pid] = {
        "member": identity(request),
        "name": body["name"],
        "age": body["age"],
        "location": body["location"],
        "orientation": body["orientation"],
        "reminder_phone": body["reminder_phone"],
        "session_date": body["session_date"],
        "status": "scheduled",
    }
    logger.info("new profile")
    return JSONResponse(status_code=201, content={"profile_id": pid})


@app.get("/profiles/{profile_id}")
async def view(profile_id: str, request: Request):
    if not identity(request):
        return fail(422, "invalid request")
    record = find(profile_id, request)
    if record is None:
        return fail(404, "profile not found")
    return {
        "name": record["name"],
        "age": record["age"],
        "location": record["location"],
        "orientation": record["orientation"],
        "session_date": record["session_date"],
        "status": record["status"],
    }


@app.patch("/profiles/{profile_id}/status")
async def set_status(profile_id: str, request: Request):
    if not identity(request):
        return fail(422, "invalid request")
    body = await object_body(request)
    if not fields(body, {"status": str}):
        return fail(422, "invalid request")
    record = find(profile_id, request)
    if record is None:
        return fail(404, "profile not found")
    if body["status"] not in ("scheduled", "completed"):
        return fail(400, "status must be one of: scheduled, completed")
    record["status"] = body["status"]
    logger.info("session updated")
    return {"status": record["status"]}


@app.post("/profiles/{profile_id}/remind")
async def send_reminder(profile_id: str, request: Request):
    if not identity(request) or await object_body(request) is None:
        return fail(422, "invalid request")
    record = find(profile_id, request)
    if record is None:
        return fail(404, "profile not found")
    if record["status"] == "completed":
        return fail(409, "session completed")
    integrations.send_sms(
        record["reminder_phone"],
        "Your profile session is on " + record["session_date"] + ".",
    )
    logger.info("reminder sent")
    return {"sent": True}


@app.post("/admin/weekly-report")
async def report(request: Request):
    body = await object_body(request)
    if not fields(body, {"week_start": str}):
        return fail(422, "invalid request")
    start = day(body["week_start"])
    if start is None:
        return fail(422, "invalid request")
    finish = start + timedelta(days=7)
    entries = []
    for pid, record in rows.items():
        session = date.fromisoformat(record["session_date"])
        if start <= session < finish:
            entries.append({
                "profile_id": pid,
                "session_date": record["session_date"],
                "status": record["status"],
            })
    integrations.send_email(
        "reports@session-partner.example.test",
        "Weekly session report",
        json.dumps(entries),
    )
    logger.info("weekly report sent")
    return {"sent": True, "count": len(entries)}
